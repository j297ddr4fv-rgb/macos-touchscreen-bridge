// SPDX-FileCopyrightText: 2026 j297ddr4fv-rgb
// SPDX-License-Identifier: LicenseRef-MITNC-1.0
import Gio from 'gi://Gio';

export const path = '/org/gnome/Shell/Extensions/XPSTouch';
export const iface = 'org.gnome.Shell.Extensions.XPSTouch';
const xml = `<node>
  <interface name="${iface}">
    <method name="GetFocus"><arg type="s" direction="out"/></method>
  </interface>
</node>`;

// Never return the title, other applications' names, or window contents.
export class FocusService {
    constructor(getWindow) {
        this._getWindow = getWindow;
    }

    start() {
        this._dbus = Gio.DBusExportedObject.wrapJSObject(xml, this);
        this._dbus.export(Gio.DBus.session, path);
    }

    stop() {
        this._dbus?.unexport();
        this._dbus = null;
    }

    GetFocus() {
        try {
            const window = this._getWindow();
            const wmClass = window?.get_wm_class();
            if (wmClass !== 'com.moonlight_stream.Moonlight' || !window.is_fullscreen())
                return '{}';
            const pid = window.get_pid();
            const id = window.get_id();
            if (!Number.isInteger(pid) || pid <= 1 || !id)
                return '{}';
            return JSON.stringify({
                wm_class: wmClass,
                pid,
                window_id: String(id),
                fullscreen: true,
            });
        } catch {
            return '{}';
        }
    }
}
