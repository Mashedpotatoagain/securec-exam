import { describe, expect, it } from 'vitest';

import {
  classifyLinuxForeground,
  classifyMacForeground,
  classifyMachineIdentity,
  classifySystemdDetectVirt,
  classifyWindowsForeground,
  describeWindows,
  parseActiveWindowId,
  parseLsappinfo,
  parseOsRelease,
  parsePsComm,
  parseTasklistCsv,
  parseXprop,
  windowsBuild,
} from '../../platform/detect';
import { normaliseProcessName } from '../../platform/exec';
import { currentPlatform } from '../../platform/index';
import { sessionType } from '../../platform/linux';
import { CATALOGUE, matchProhibited, summariseMatches } from '../../platform/processes';

describe('virtual machine identity', () => {
  it('recognises common guests from the hardware identity', () => {
    const guests = [
      { manufacturer: 'innotek GmbH', model: 'VirtualBox' },
      { manufacturer: 'VMware, Inc.', model: 'VMware Virtual Platform' },
      { manufacturer: 'VMware, Inc.', model: 'VMware20,1' },
      { manufacturer: 'QEMU', model: 'Standard PC (Q35 + ICH9, 2009)' },
      { manufacturer: 'Microsoft Corporation', model: 'Virtual Machine' },
      { manufacturer: 'Parallels Software International Inc.', model: 'Parallels Virtual Platform' },
      { manufacturer: 'Xen', model: 'HVM domU' },
      { model: 'VirtualMac2,1' },
    ];
    for (const identity of guests) {
      expect(classifyMachineIdentity(identity).status, JSON.stringify(identity)).toBe('CONFIRMED_CONDITION');
    }
  });

  it('does not flag physical machines, including ones made by Microsoft', () => {
    const physical = [
      { manufacturer: 'LENOVO', model: '20XW00FRUS' },
      { manufacturer: 'Dell Inc.', model: 'XPS 13 9310' },
      { manufacturer: 'Microsoft Corporation', model: 'Surface Laptop 5' },
      { manufacturer: 'HP', model: 'HP EliteBook 840 G8 Notebook PC' },
      { model: 'MacBookPro18,3' },
    ];
    for (const identity of physical) {
      expect(classifyMachineIdentity(identity).status, JSON.stringify(identity)).toBe('SUPPORTED_ACTIVE');
    }
  });

  it('treats an enabled hypervisor on physical hardware as normal, not a finding', () => {
    const result = classifyMachineIdentity({ manufacturer: 'LENOVO', model: '20XW00FRUS', hypervisorPresent: true });
    expect(result.status).toBe('SUPPORTED_ACTIVE');
    expect(result.detail).toContain('not a finding');
  });

  it('reports missing identity as unverifiable rather than as a pass', () => {
    expect(classifyMachineIdentity({}).status).toBe('UNABLE_TO_VERIFY');
    expect(classifyMachineIdentity({ manufacturer: ' ', model: '' }).status).toBe('UNABLE_TO_VERIFY');
  });

  it('reads systemd-detect-virt output', () => {
    expect(classifySystemdDetectVirt('none\n')?.status).toBe('SUPPORTED_ACTIVE');
    expect(classifySystemdDetectVirt('kvm\n')).toMatchObject({ status: 'CONFIRMED_CONDITION', data: { indicator: 'kvm' } });
    expect(classifySystemdDetectVirt('wsl')?.status).toBe('CONFIRMED_CONDITION');
    expect(classifySystemdDetectVirt('')).toBeNull();
  });
});

describe('process list parsing', () => {
  it('parses tasklist CSV output', () => {
    const output =
      '"System Idle Process","0","Services","0","8 K"\r\n"chrome.exe","1234","Console","1","250,100 K"\r\n' +
      '"TeamViewer_Service.exe","88","Services","0","9,000 K"\r\n"Code.exe","9","Console","1","1 K"\r\n';
    expect(parseTasklistCsv(output)).toEqual(['system idle process', 'chrome', 'teamviewer_service', 'code']);
    expect(parseTasklistCsv('')).toEqual([]);
  });

  it('parses ps output with and without paths', () => {
    const output = '/sbin/launchd\n/Applications/zoom.us.app/Contents/MacOS/zoom.us\n  obs  \nsystemd\n/usr/libexec/screensharingd\n';
    expect(parsePsComm(output)).toEqual(['launchd', 'zoom.us', 'obs', 'systemd', 'screensharingd']);
  });

  it('normalises process names', () => {
    expect(normaliseProcessName('C:\\Program Files\\AnyDesk\\AnyDesk.exe')).toBe('anydesk');
    expect(normaliseProcessName('/Applications/OBS.app')).toBe('obs');
  });
});

describe('prohibited application matching', () => {
  const all = ['remote_access', 'screen_sharing', 'screen_capture'];

  it('reports only catalogue matches, never the rest of the process list', () => {
    const running = ['chrome', 'code', 'spotify', 'whatsapp', 'anydesk', 'explorer', 'obs64', 'keepassxc'];
    const matches = matchProhibited(running, all);
    expect(matches.map((m) => m.id).sort()).toEqual(['anydesk', 'obs']);
    const serialised = JSON.stringify(matches);
    for (const personal of ['chrome', 'spotify', 'whatsapp', 'keepassxc', 'code']) {
      expect(serialised).not.toContain(personal);
    }
  });

  it('respects the categories the examination asks for', () => {
    const running = ['anydesk', 'zoom', 'obs64'];
    expect(matchProhibited(running, ['remote_access']).map((m) => m.id)).toEqual(['anydesk']);
    expect(matchProhibited(running, ['screen_capture']).map((m) => m.id)).toEqual(['obs']);
    expect(matchProhibited(running, [])).toEqual([]);
  });

  it('distinguishes an installed service, a running application and an active session', () => {
    expect(matchProhibited(['teamviewer_service'], all)[0]).toMatchObject({ id: 'teamviewer', kind: 'service' });
    expect(matchProhibited(['teamviewer_service', 'teamviewer'], all)[0]).toMatchObject({ kind: 'application' });
    expect(matchProhibited(['zoom'], all)[0]).toMatchObject({ id: 'zoom', kind: 'application' });
    expect(matchProhibited(['zoom', 'cpthost'], all)[0]).toMatchObject({ id: 'zoom', kind: 'active_session' });
  });

  it('summarises honestly: a service alone is unverifiable, not a violation and not a pass', () => {
    const service = summariseMatches(matchProhibited(['teamviewer_service'], all), 'remote-access');
    expect(service.status).toBe('UNABLE_TO_VERIFY');
    expect(service.detail).toContain('not a violation');

    const application = summariseMatches(matchProhibited(['anydesk'], all), 'remote-access');
    expect(application.status).toBe('POTENTIAL_VIOLATION');
    expect(application.detail).toContain('cannot be determined');

    const active = summariseMatches(matchProhibited(['zoom', 'cpthost'], all), 'screen-sharing');
    expect(active.status).toBe('POTENTIAL_VIOLATION');
    expect(active.detail).toContain('session in progress');

    const none = summariseMatches([], 'remote-access');
    expect(none.status).toBe('SUPPORTED_ACTIVE');
    // "Nothing listed is running" is all that can be claimed, never "confirmed" anything.
    expect(none.detail).toBe('No listed remote-access application is running.');
    for (const result of [service, application, active, none]) expect(result.status).not.toBe('CONFIRMED_CONDITION');
  });

  it('covers every tool named in the specification', () => {
    const ids = new Set(CATALOGUE.map((entry) => entry.id));
    for (const required of ['anydesk', 'teamviewer', 'rustdesk', 'chrome_remote_desktop', 'microsoft_remote_desktop', 'vnc', 'zoom', 'teams', 'obs']) {
      expect(ids.has(required), required).toBe(true);
    }
    for (const entry of CATALOGUE) {
      for (const name of [...entry.application, ...(entry.service ?? []), ...(entry.activeSession ?? [])]) {
        expect(name, entry.id).toBe(name.toLowerCase());
        expect(name.endsWith('.exe'), entry.id).toBe(false);
      }
    }
  });
});

describe('foreground classification', () => {
  it('Windows: separates the shell, the task switcher, assistive tools and applications', () => {
    expect(classifyWindowsForeground('chrome', 'Chrome_WidgetWin_1', false)).toBe('other_application');
    expect(classifyWindowsForeground('explorer', 'CabinetWClass', false)).toBe('other_application'); // a File Explorer window
    expect(classifyWindowsForeground('explorer', 'Shell_TrayWnd', false)).toBe('system_ui'); // the taskbar
    expect(classifyWindowsForeground('explorer', 'XamlExplorerHostIslandWindow', false)).toBe('task_switcher');
    expect(classifyWindowsForeground('explorer', 'MultitaskingViewFrame', false)).toBe('task_switcher');
    expect(classifyWindowsForeground('consent', '', false)).toBe('system_ui'); // UAC
    expect(classifyWindowsForeground('LockApp', 'Windows.UI.Core.CoreWindow', false)).toBe('system_ui');
    expect(classifyWindowsForeground('ShellExperienceHost', 'Windows.UI.Core.CoreWindow', false)).toBe('system_ui');
    expect(classifyWindowsForeground('Narrator', '', false)).toBe('accessibility');
    expect(classifyWindowsForeground('Magnify', 'MagUIClass', false)).toBe('accessibility');
    expect(classifyWindowsForeground('Taskmgr', 'TaskManagerWindow', false)).toBe('other_application');
    expect(classifyWindowsForeground('SecureC Exam', 'Chrome_WidgetWin_1', true)).toBe('self');
    expect(classifyWindowsForeground('', '', false)).toBe('unknown');
  });

  it('macOS: classifies by bundle identifier', () => {
    const own = ['edu.securec.exam.student', 'SecureC Exam'] as const;
    expect(classifyMacForeground('com.apple.Safari', 'Safari', ...own)).toBe('other_application');
    expect(classifyMacForeground('com.apple.loginwindow', 'loginwindow', ...own)).toBe('system_ui');
    expect(classifyMacForeground('com.apple.SecurityAgent', 'SecurityAgent', ...own)).toBe('system_ui');
    expect(classifyMacForeground('com.apple.dock', 'Dock', ...own)).toBe('task_switcher');
    expect(classifyMacForeground('com.apple.VoiceOver', 'VoiceOver', ...own)).toBe('accessibility');
    expect(classifyMacForeground('edu.securec.exam.student', 'SecureC Exam', ...own)).toBe('self');
    expect(classifyMacForeground('', '', ...own)).toBe('unknown');
    expect(parseLsappinfo('"LSDisplayName"="Google Chrome"\n"CFBundleIdentifier"="com.google.Chrome"\n')).toEqual({
      name: 'Google Chrome',
      bundleId: 'com.google.Chrome',
    });
  });

  it('Linux X11: classifies by window class and reads xprop output', () => {
    expect(classifyLinuxForeground('firefox', false)).toBe('other_application');
    expect(classifyLinuxForeground('gnome-shell', false)).toBe('system_ui');
    expect(classifyLinuxForeground('orca', false)).toBe('accessibility');
    expect(classifyLinuxForeground('securec-exam', true)).toBe('self');
    expect(classifyLinuxForeground('', false)).toBe('unknown');
    expect(parseActiveWindowId('_NET_ACTIVE_WINDOW(WINDOW): window id # 0x3a00007\n')).toBe('0x3a00007');
    expect(parseActiveWindowId('_NET_ACTIVE_WINDOW(WINDOW): window id # 0x0\n')).toBeNull();
    expect(parseActiveWindowId('garbage')).toBeNull();
    expect(parseXprop('WM_CLASS(STRING) = "gnome-terminal-server", "Gnome-terminal"\n_NET_WM_PID(CARDINAL) = 4242\n')).toEqual({
      wmClass: 'gnome-terminal-server',
      pid: 4242,
    });
    expect(parseXprop('WM_CLASS:  not found.\n')).toEqual({ wmClass: '', pid: null });
  });
});

describe('operating system identification', () => {
  it('distinguishes Windows 10 from Windows 11 by build', () => {
    expect(windowsBuild('10.0.26200')).toBe(26200);
    expect(describeWindows('10.0.26200')).toBe('Windows 11 (build 26200)');
    expect(describeWindows('10.0.19045')).toBe('Windows 10 (build 19045)');
    expect(windowsBuild('weird')).toBeNull();
  });

  it('reads /etc/os-release', () => {
    const ubuntu = 'PRETTY_NAME="Ubuntu 24.04.1 LTS"\nNAME="Ubuntu"\nVERSION_ID="24.04"\nID=ubuntu\nID_LIKE=debian\n';
    expect(parseOsRelease(ubuntu)).toEqual({ id: 'ubuntu', versionId: '24.04', name: 'Ubuntu 24.04.1 LTS' });
    expect(parseOsRelease('ID=fedora\nVERSION_ID=41\nNAME="Fedora Linux"\n')).toEqual({ id: 'fedora', versionId: '41', name: 'Fedora Linux' });
  });

  it('detects the Linux session type without asking the student to change it', () => {
    expect(sessionType({ XDG_SESSION_TYPE: 'wayland' })).toBe('wayland');
    expect(sessionType({ WAYLAND_DISPLAY: 'wayland-0', DISPLAY: ':0' })).toBe('wayland');
    expect(sessionType({ XDG_SESSION_TYPE: 'x11', DISPLAY: ':0' })).toBe('x11');
    expect(sessionType({})).toBe('unknown');
  });

  it('maps Node platforms', () => {
    expect(currentPlatform('win32')).toBe('windows');
    expect(currentPlatform('darwin')).toBe('macos');
    expect(currentPlatform('linux')).toBe('linux');
    expect(currentPlatform('freebsd')).toBeNull();
  });
});
