"""Tray-first Raphael with user-triggered, verified release downloads.

The existing app engine is untouched. No network poller, extra service or
silent installation is started. Inno Setup guards the running application.
"""
from __future__ import annotations

import threading
import tkinter as tk
from tkinter import messagebox, ttk

import app
from install_handoff import prepare_install, launch_installer
from runtime_paths import user_data_root
from update_flow import UpdateFlow
from update_service import download_verified, fetch_latest, verify_cached


class UpdatableRaphaelApp(app.RaphaelApp):
    def _build_ui(self):
        super()._build_ui()
        toolbar = next((child for child in self.root.winfo_children()
                        if isinstance(child, tk.Frame) and child.cget('bg') == '#11161E'), None)
        if toolbar is None:
            raise RuntimeError('Raphael toolbar layout changed; updater controls cannot be added')
        self._update_flow = UpdateFlow()
        self._update_button = ttk.Button(toolbar, text='Check for updates',
                                         style='Secondary.TButton', command=self.check_for_updates)
        self._update_button.pack(side='right', padx=(0, 10))
        self._install_button = ttk.Button(toolbar, text='Install update',
                                          style='Secondary.TButton', command=self.install_update)

    def _on_ui(self, callback):
        try:
            self.root.after(0, callback)
        except (RuntimeError, tk.TclError):
            pass

    def _update_ready(self):
        if not getattr(self, '_force_exit', False):
            self._update_button.configure(state='normal', text='Check for updates')

    def _hide_installer(self):
        self._install_button.pack_forget()
        self._install_button.configure(state='disabled')

    def check_for_updates(self):
        if not self._update_flow.begin():
            return
        self._hide_installer()
        self._update_button.configure(state='disabled', text='Checking...')

        def work():
            try:
                release = fetch_latest(app.VERSION)
            except Exception as exc:
                self._on_ui(lambda reason=str(exc): self._update_failure(reason))
            else:
                self._on_ui(lambda: self._show_release(release))

        threading.Thread(target=work, daemon=True, name='Raphael-UpdateCheck').start()

    def _update_failure(self, reason: str):
        self._update_flow.fail(reason)
        self._hide_installer()
        self._update_ready()
        messagebox.showwarning('Raphael updates', f'Update could not be completed.\n\n{reason}', parent=self.root)

    def _show_release(self, release):
        if release is None:
            self._update_flow.reset()
            self._update_ready()
            messagebox.showinfo('Raphael updates',
                                'No newer public release is available.\n\n'
                                'Private GitHub test builds are not offered as updates.', parent=self.root)
            return
        self._update_flow.start_download()
        self._update_button.configure(text=f'Downloading v{release.version}...')

        def work():
            try:
                updates = user_data_root() / 'updates'
                path = download_verified(release, updates)
                if not verify_cached(release, path, updates):
                    raise ValueError('Installer verification failed')
            except Exception as exc:
                self._on_ui(lambda reason=str(exc): self._update_failure(reason))
            else:
                self._on_ui(lambda: self._download_complete(release, path))

        threading.Thread(target=work, daemon=True, name='Raphael-UpdateDownload').start()

    def _download_complete(self, release, path):
        self._update_flow.set_ready(release, path)
        self._update_ready()
        self._install_button.configure(state='normal', text=f'Install update v{release.version}')
        self._install_button.pack(side='right', padx=(0, 10))
        messagebox.showinfo('Raphael update ready',
                            f'Raphael v{release.version} has been downloaded and its checksum checked.\n\n'
                            'Choose Install update when you are finished livestreaming. '
                            'Windows Security may display its normal warnings.', parent=self.root)

    def install_update(self):
        if not self._update_flow.can_install or getattr(self, '_force_exit', False):
            return
        release, path = self._update_flow.release, self._update_flow.path
        if not messagebox.askyesno('Install Raphael update',
                f'Install Raphael v{release.version}?\n\n'
                'Only continue if your livestream has ended and speech has finished.\n\n'
                'The installer will ask you to exit Raphael completely from its system tray '
                'before replacing any files. You can cancel without updating.', parent=self.root):
            return
        self._install_button.configure(state='disabled')
        try:
            approved = prepare_install(release, path, user_data_root() / 'updates')
            launch_installer(approved)
        except Exception as exc:
            self._install_button.configure(state='normal')
            messagebox.showwarning('Raphael updates',
                                   f'Installer was not started. Your current Raphael is unchanged.\n\n{exc}',
                                   parent=self.root)
        else:
            messagebox.showinfo('Raphael updates',
                                'When Windows Setup asks, exit Raphael from its system tray. '
                                'The installer will continue after Raphael has closed.\n\n'
                                'If you are still streaming, cancel Setup instead.', parent=self.root)


def main():
    app.RaphaelApp = UpdatableRaphaelApp
    app.main()


if __name__ == '__main__':
    main()
