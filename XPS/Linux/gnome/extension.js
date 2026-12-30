// SPDX-FileCopyrightText: 2026 j297ddr4fv-rgb
// SPDX-License-Identifier: LicenseRef-MITNC-1.0
import Shell from 'gi://Shell';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {FocusService} from './focus.js';

export default class XPSTouchFocus extends Extension {
    enable() {
        this._service = new FocusService(() => {
            if (Main.sessionMode.isLocked || Main.actionMode !== Shell.ActionMode.NORMAL)
                return null;
            return global.display.focus_window;
        });
        this._service.start();
    }

    disable() {
        this._service?.stop();
        this._service = null;
    }
}
