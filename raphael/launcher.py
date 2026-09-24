"""Installed Raphael entrypoint with an opt-in GitHub Releases updater.

The existing stream/TTS/overlay engine in app.py remains unchanged. No
polling, background service, or automatic installer execution is added.
"""
from __future__ import annotations

import os
import threading
import tkinter as tk
from tkinter import messagebox, ttk

import app
from runtime_paths import user_data_root
from update_service import fetch_latest, download_verified


class UpdatableRaphaelApp(app.RaphaelApp):
    def _build_ui(self):
        super()._build_ui()
        toolbar = next((child for child in self.root.winfo_children()
                        if isinstance(child, tk.Frame) and child.cget('bg') == '#11161E'), None)
        if toolbar is None:
            raise RuntimeError('Raphael toolbar layout changed; update button could not be added')
        self._update_button = ttk.Button(toolbar, text='Check for updates',
                                         style='Secondary.TButton', command=self.check_for_updates)
        self._update_button.pack(side='right', padx=(0, 10))
        self._update_busy = False

    def _on_ui(self, callback):
        try:
            self.root.after(0, callback)
        except (RuntimeError, tk.TclError):
            pass  # Raphael closed while a manually requested check ran.

    def _update_ready(self):
        self._update_busy = False
        if not getattr(self, '_force_exit', False):
            self._update_button.configure(state='normal')

    def check_for_updates(self):
        if self._update_busy:
            return
        self._update_busy = True
        self._update_button.configure(state='disabled')

        def work():
            try:
                release = fetch_latest(app.VERSION)
            except Exception as exc:
                self._on_ui(lambda error=str(exc): self._update_failure(error))
            else:
                self._on_ui(lambda: self._show_release(release))

        threading.Thread(target=work, daemon=True, name='Raphael-UpdateCheck').start()

    def _update_failure(self, reason: str):
        self._update_ready()
        messagebox.showwarning('Raphael updates', f'Update check was not completed.\n\n{reason}', parent=self.root)

    def _show_release(self, release):
        if release is None:
            self._update_ready()
            messagebox.showinfo('Raphael updates',
                                'No newer verified public release is available.\n\n'
                                'Private GitHub test builds are not offered as updates.', parent=self.root)
            return
        approve = messagebox.askyesno('Raphael update available',
              f'Installed: {app.VERSION}\nAvailable: {release.version}\n\n'
              f'Download {release.name} from RaphaelAlert?\n\n'
              'Raphael will verify the file size and SHA-256 checksum. '
              'The update will NOT install while Raphael is open or during a livestream.\n\n'
              'GitHub-hosted checksums are not independent publisher authentication.',
              parent=self.root)
        if not approve:
            self._update_ready()
            return

        def work():
            try:
                target = download_verified(release, user_data_root() / 'updates')
            except Exception as exc:
                self._on_ui(lambda error=str(exc): self._update_failure(error))
            else:
                self._on_ui(lambda path=target: self._download_complete(path))

        threading.Thread(target=work, daemon=True, name='Raphael-UpdateDownload').start()

    def _download_complete(self, path):
        self._update_ready()
        if messagebox.askyesno('Raphael installer downloaded',
            f'Verified download saved:\n{path}\n\n'
            'Before installing: finish your livestream, exit Raphael completely from '
            'the system tray, scan the installer with Windows Security, then double-click it.\n\n'
            'Open the downloaded installer folder now?', parent=self.root):
            try:
                if os.name == 'nt':
                    os.startfile(str(path.parent))
            except OSError as exc:
                messagebox.showwarning('Raphael updates', f'Could not open the folder: {exc}', parent=self.root)


def main():
    app.RaphaelApp = UpdatableRaphaelApp
    app.main()


if __name__ == '__main__':
    main()
