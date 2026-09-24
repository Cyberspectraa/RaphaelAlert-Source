"""Installed Raphael entrypoint with on-demand verified update downloads.

The existing speech, overlay and TikFinity engine stays in app.py. No startup
polling, separate update service, silent install or forced process shutdown.
"""
from __future__ import annotations

import threading
import tkinter as tk
from tkinter import messagebox, ttk

import app
from runtime_paths import user_data_root
from update_client import UpdateRejected
from update_flow import UpdateFlow
from update_service import fetch_latest, download_verified, verify_cached
from install_handoff import launch_installer


class UpdatableRaphaelApp(app.RaphaelApp):
    def _build_ui(self):
        super()._build_ui()
        toolbar = next((child for child in self.root.winfo_children()
                        if isinstance(child, tk.Frame) and child.cget('bg') == '#11161E'), None)
        if toolbar is None:
            raise RuntimeError('Raphael toolbar layout changed; update buttons could not be added')
        self._update_flow = UpdateFlow()
        self._ready_release = None
        self._download_cancel = threading.Event()
        self._update_button = ttk.Button(toolbar, text='Check for updates',
                                         style='Secondary.TButton', command=self.check_for_updates)
        self._update_button.pack(side='right', padx=(0, 10))
        self._install_button = ttk.Button(toolbar, text='Install update',
                                          style='Secondary.TButton', command=self.install_update,
                                          state='disabled')
        self._install_button.pack(side='right', padx=(0, 8))
        self._cancel_download_button = ttk.Button(toolbar, text='Cancel download',
                    style='Secondary.TButton', command=self.cancel_update_download)
        self._cancel_download_button.pack_forget()

    def _on_ui(self, callback):
        try:
            self.root.after(0, callback)
        except (RuntimeError, tk.TclError):
            pass  # The user exited Raphael while a requested check ran.

    def _update_ready(self):
        if getattr(self, '_force_exit', False):
            return
        self._update_button.configure(text='Check for updates', state='normal')
        self._cancel_download_button.pack_forget()
        self._install_button.configure(state='normal' if self._update_flow.state == 'ready' else 'disabled')

    def check_for_updates(self):
        if not self._update_flow.begin():
            return
        self._ready_release = None
        self._download_cancel.clear()
        self._install_button.configure(state='disabled')
        self._update_button.configure(text='Checking for updates...', state='disabled')

        def work():
            try:
                release = fetch_latest(app.VERSION)
            except Exception as exc:
                self._on_ui(lambda error=str(exc): self._update_failure(error))
            else:
                self._on_ui(lambda found=release: self._show_release(found))

        threading.Thread(target=work, daemon=True, name='Raphael-UpdateCheck').start()

    def _update_failure(self, reason: str):
        self._ready_release = None
        self._update_flow.fail(reason)
        self._update_ready()
        if 'cancelled' in reason.lower():
            messagebox.showinfo('Raphael updates', 'Update download cancelled.', parent=self.root)
        else:
            messagebox.showwarning('Raphael updates',
                                   f'Update check or download was not completed.\n\n{reason}', parent=self.root)

    def _show_release(self, release):
        if release is None:
            self._update_flow.reset()
            self._update_ready()
            messagebox.showinfo('Raphael updates',
                                'No newer verified public release is available.\n\n'
                                'Private GitHub test builds are not offered as updates.', parent=self.root)
            return
        # No second Yes/No prompt: checking for updates begins a verified download.
        self._update_flow.start_download()
        self._update_button.configure(text=f'Downloading v{release.version}...', state='disabled')
        self._cancel_download_button.pack(side='right', padx=(0, 8))
        self._cancel_download_button.configure(state='normal')
        updates_dir = user_data_root() / 'updates'

        def work():
            try:
                target = download_verified(release, updates_dir, cancel=self._download_cancel.is_set)
                if self._download_cancel.is_set():
                    raise UpdateRejected('Update download cancelled')
                if not verify_cached(release, target, updates_dir):
                    raise UpdateRejected('The downloaded installer did not pass verification')
            except Exception as exc:
                self._on_ui(lambda error=str(exc): self._update_failure(error))
            else:
                self._on_ui(lambda path=target, found=release: self._download_complete(found, path))

        threading.Thread(target=work, daemon=True, name='Raphael-UpdateDownload').start()

    def cancel_update_download(self):
        if self._update_flow.state == 'downloading':
            self._download_cancel.set()
            self._cancel_download_button.configure(state='disabled')
            self._update_button.configure(text='Cancelling download...', state='disabled')

    def _download_complete(self, release, path):
        if self._download_cancel.is_set():
            self._update_failure('Update download cancelled')
            return
        # `download_verified` and `verify_cached` both succeeded off the UI thread.
        self._update_flow.set_ready(release.version, path)
        self._ready_release = release
        self._update_ready()
        messagebox.showinfo('Raphael update ready',
                            f'Raphael v{release.version} has been downloaded and verified.\n\n'
                            'Choose Install update when you have finished livestreaming. '
                            'Raphael will not install or close itself automatically.', parent=self.root)

    def install_update(self):
        if self._update_flow.state != 'ready' or self._ready_release is None:
            return
        release = self._ready_release
        path = self._update_flow.ready_path
        if path is None:
            return
        # Raphael has no authoritative TikTok live-state signal. User confirmation
        # is required, then the existing Inno Setup running-instance guard asks
        # the user to exit Raphael from its tray before replacing any files.
        confirm = messagebox.askyesno('Install Raphael update',
            f'Install Raphael v{release.version}?\n\n'
            'Confirm you are no longer livestreaming and speech has finished. '
            'The normal Windows installer will open. If Raphael is still running, '
            'finish using it and exit from its system tray when the installer asks.\n\n'
            'The installer is unsigned; do not bypass any Windows Security warning. '
            'You can cancel now and install later.', parent=self.root)
        if not confirm:
            return
        self._install_button.configure(state='disabled')
        try:
            launch_installer(release, path, user_data_root() / 'updates',
                             is_stream_active=None, user_confirmed_unknown=True)
        except Exception as exc:
            self._install_button.configure(state='normal')
            messagebox.showwarning('Raphael updates', f'Installer could not be started.\n\n{exc}', parent=self.root)
        else:
            # Do not launch a second copy if the button is pressed repeatedly.
            self._ready_release = None
            self._update_flow.reset()
            self._update_button.configure(text='Check for updates', state='normal')


def main():
    app.RaphaelApp = UpdatableRaphaelApp
    app.main()


if __name__ == '__main__':
    main()
