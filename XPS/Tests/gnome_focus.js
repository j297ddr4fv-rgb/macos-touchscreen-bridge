// SPDX-FileCopyrightText: 2026 j297ddr4fv-rgb
// SPDX-License-Identifier: LicenseRef-MITNC-1.0
// Only run under dbus-run-session. No GNOME Shell instance or real windows.
import Gio from 'gi://Gio';
import {FocusService, path, iface} from '../Linux/gnome/focus.js';

const bus = Gio.DBus.session;
const call = () => new Promise((resolve, reject) => {
    bus.call(bus.get_unique_name(), path, iface, 'GetFocus', null, null,
        Gio.DBusCallFlags.NO_AUTO_START, 1000, null, (connection, res) => {
            try {
                resolve(connection.call_finish(res).deepUnpack()[0]);
            } catch (e) {
                reject(e);
            }
        });
});

const moonlight = {
    get_pid: () => 42,
    get_id: () => 6,
    get_wm_class: () => 'com.moonlight_stream.Moonlight',
    is_fullscreen: () => true,
};
let sample = null;
const service = new FocusService(() => sample);
service.start();
try {
    for (sample of [
        null,
        {...moonlight, get_wm_class: () => 'another.app'},
        {...moonlight, is_fullscreen: () => false},
        {...moonlight, get_pid: () => 0},
        {...moonlight, get_id: () => null},
        {...moonlight, get_pid: () => { throw new Error('window went away'); }},
    ]) {
        if (await call() !== '{}')
            throw new Error('unexpected window information');
    }
    sample = moonlight;
    const value = JSON.parse(await call());
    if (value.pid !== 42 || value.window_id !== '6' || !value.fullscreen ||
        value.wm_class !== moonlight.get_wm_class() || Object.keys(value).length !== 4)
        throw new Error('unexpected reply');
} finally {
    service.stop();
}
let removed = false;
try {
    await call();
} catch {
    removed = true;
}
if (!removed)
    throw new Error('object was not removed');
print('PASS 6 rejections, fullscreen Moonlight, D-Bus teardown');
