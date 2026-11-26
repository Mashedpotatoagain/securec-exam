/**
 * Pure interpretation of what the operating system reports. Kept free of I/O so
 * every rule can be unit-tested on any machine.
 */

import type { ForegroundKind, ProbeResult } from './types';

// ----- virtual machines ------------------------------------------------------

const GUEST_MARKERS = [
  'virtualbox', 'vmware', 'kvm', 'qemu', 'bochs', 'parallels', 'xen', 'hvm domu', 'bhyve',
  'virtual machine', 'innotek', 'virtualmac', 'utm', 'proxmox', 'ovirt', 'openstack', 'amazon ec2',
  'google compute engine', 'droplet',
];

export interface MachineIdentity {
  manufacturer?: string;
  model?: string;
  bios?: string;
  /** True when a hypervisor is present. On Windows this is also true on physical machines that
   *  use Hyper-V, WSL2, Windows Sandbox or virtualisation-based security, so it proves nothing. */
  hypervisorPresent?: boolean;
}

/**
 * Decide whether the reported hardware identity is that of a virtual machine.
 *
 * Installed virtualisation software and enabled hardware virtualisation are not
 * findings. Only the machine's own identity (it describes itself as virtual
 * hardware) counts.
 */
export function classifyMachineIdentity(identity: MachineIdentity): ProbeResult {
  const fields = [identity.manufacturer, identity.model, identity.bios].map((v) => (v ?? '').trim());
  if (fields.every((v) => v === '')) {
    return { status: 'UNABLE_TO_VERIFY', detail: 'The system did not report its hardware identity.' };
  }
  const haystack = fields.join(' | ').toLowerCase();
  const marker = GUEST_MARKERS.find((m) => haystack.includes(m));
  // "Microsoft Corporation / Virtual Machine" is a Hyper-V guest; a Surface is "Microsoft Corporation / Surface ...".
  if (marker) {
    return {
      status: 'CONFIRMED_CONDITION',
      detail: `This system identifies itself as virtual hardware (${fields.filter(Boolean).slice(0, 2).join(', ')}).`,
      data: { indicator: marker },
    };
  }
  const note = identity.hypervisorPresent
    ? ' Hardware virtualisation is in use on this machine (for example WSL2 or Windows security features); that is normal and not a finding.'
    : '';
  return { status: 'SUPPORTED_ACTIVE', detail: `The system reports physical hardware.${note}`, data: { indicator: null } };
}

/** Interpret `systemd-detect-virt` output. */
export function classifySystemdDetectVirt(output: string): ProbeResult | null {
  const value = output.trim().toLowerCase();
  if (!value) return null;
  if (value === 'none') {
    return { status: 'SUPPORTED_ACTIVE', detail: 'The system reports physical hardware.', data: { indicator: null } };
  }
  return {
    status: 'CONFIRMED_CONDITION',
    detail: `The system reports that it is running under ${value}.`,
    data: { indicator: value },
  };
}

// ----- process lists ---------------------------------------------------------

/** Parse `tasklist /FO CSV /NH` into lower-cased names without ".exe". */
export function parseTasklistCsv(output: string): string[] {
  const names = new Set<string>();
  for (const line of output.split(/\r?\n/)) {
    const match = /^"([^"]+)"/.exec(line);
    if (match?.[1]) names.add(match[1].toLowerCase().replace(/\.exe$/, ''));
  }
  return [...names];
}

/** Parse `ps -axo comm=` / `ps -eo comm=` into lower-cased base names. */
export function parsePsComm(output: string): string[] {
  const names = new Set<string>();
  for (const line of output.split('\n')) {
    const trimmed = line.trim();
    if (!trimmed) continue;
    const base = trimmed.replace(/^.*\//, '').toLowerCase().replace(/\.app$/, '');
    if (base) names.add(base);
  }
  return [...names];
}

// ----- foreground classification --------------------------------------------

const WINDOWS_SWITCHER_CLASSES = new Set([
  'multitaskingviewframe', 'xamlexplorerhostislandwindow', 'taskswitcherwnd', 'foregroundstaging',
  'taskswitcheroverlaywnd',
]);
const WINDOWS_SHELL_CLASSES = new Set([
  'shell_traywnd', 'shell_secondarytraywnd', 'progman', 'workerw', 'notifyiconoverflowwindow',
  'toplevelwindowforoverflowxamlisland', 'tasklistthumbnailwnd', 'dv2controlhost', 'windows.ui.core.corewindow',
  'shell_inputswitchtoplevelwindow', 'systemtray_main',
]);
const WINDOWS_SYSTEM_PROCESSES = new Set([
  'shellexperiencehost', 'startmenuexperiencehost', 'searchhost', 'searchapp', 'searchui', 'lockapp',
  'logonui', 'consent', 'credentialuibroker', 'textinputhost', 'dwm', 'csrss', 'winlogon', 'shellhost',
  'securityhealthsystray', 'securityhealthhost', 'sihost', 'ctfmon', 'usernotificationcenter', 'pickerhost',
]);
const WINDOWS_ACCESSIBILITY = new Set([
  'narrator', 'magnify', 'osk', 'atbroker', 'nvda', 'jfw', 'zt', 'zoomtext', 'voiceaccess', 'livecaptions',
  'sapisvr', 'windowsspeechrecognition',
]);

export function classifyWindowsForeground(processName: string, windowClass: string, isSelf: boolean): ForegroundKind {
  const name = processName.trim().toLowerCase().replace(/\.exe$/, '');
  const cls = windowClass.trim().toLowerCase();
  if (isSelf) return 'self';
  if (!name && !cls) return 'unknown';
  if (WINDOWS_SWITCHER_CLASSES.has(cls)) return 'task_switcher';
  if (WINDOWS_ACCESSIBILITY.has(name)) return 'accessibility';
  if (WINDOWS_SYSTEM_PROCESSES.has(name)) return 'system_ui';
  if (name === 'explorer') {
    // Explorer hosts both the shell (taskbar, desktop) and File Explorer windows.
    return WINDOWS_SHELL_CLASSES.has(cls) ? 'system_ui' : 'other_application';
  }
  if (!name) return 'unknown';
  return 'other_application';
}

const MAC_SYSTEM_BUNDLES = new Set([
  'com.apple.loginwindow', 'com.apple.notificationcenterui', 'com.apple.controlcenter',
  'com.apple.securityagent', 'com.apple.usernotificationcenter', 'com.apple.systemuiserver',
  'com.apple.coreservices.uiagent', 'com.apple.screensaver.engine', 'com.apple.authenticationservices.helper',
  'com.apple.localauthentication.ui', 'com.apple.windowmanager', 'com.apple.textinputmenuagent',
  'com.apple.softwareupdatenotificationmanager',
]);
const MAC_SWITCHER_BUNDLES = new Set(['com.apple.dock', 'com.apple.exposelauncher', 'com.apple.launchpad.launcher']);
const MAC_ACCESSIBILITY_BUNDLES = new Set([
  'com.apple.voiceover', 'com.apple.voiceoverutility', 'com.apple.assistivecontrol', 'com.apple.keyboardviewer',
  'com.apple.accessibility.universalaccessd', 'com.apple.voicecontrol', 'com.apple.speech.speechrecognitionserver',
]);

export function classifyMacForeground(bundleId: string, name: string, ownBundleId: string, ownName: string): ForegroundKind {
  const id = bundleId.trim().toLowerCase();
  const display = name.trim().toLowerCase();
  if (!id && !display) return 'unknown';
  if ((id && id === ownBundleId.toLowerCase()) || (display && display === ownName.toLowerCase())) return 'self';
  if (MAC_SWITCHER_BUNDLES.has(id)) return 'task_switcher';
  if (MAC_ACCESSIBILITY_BUNDLES.has(id)) return 'accessibility';
  if (MAC_SYSTEM_BUNDLES.has(id)) return 'system_ui';
  return 'other_application';
}

/** Parse `lsappinfo info -only name -only bundleid <ASN>` output. */
export function parseLsappinfo(output: string): { name: string; bundleId: string } {
  const name = /"LSDisplayName"\s*=\s*"([^"]*)"/.exec(output)?.[1] ?? '';
  const bundleId = /"CFBundleIdentifier"\s*=\s*"([^"]*)"/.exec(output)?.[1] ?? '';
  return { name, bundleId };
}

const LINUX_SYSTEM_CLASSES = new Set([
  'gnome-shell', 'plasmashell', 'xfce4-panel', 'xfdesktop', 'cinnamon', 'mutter', 'budgie-panel', 'mate-panel',
  'polkit-gnome-authentication-agent-1', 'polkit-kde-authentication-agent-1', 'polkit-mate-authentication-agent-1',
  'gnome-screensaver', 'xscreensaver', 'light-locker', 'i3lock', 'notification-daemon', 'dunst', 'xfce4-notifyd',
  'gcr-prompter', 'ibus-ui-gtk3', 'nm-applet',
]);
const LINUX_ACCESSIBILITY_CLASSES = new Set(['orca', 'onboard', 'florence', 'kmag', 'kmousetool', 'caribou']);

/** Parse `xprop -id <id> WM_CLASS _NET_WM_PID` output. */
export function parseXprop(output: string): { wmClass: string; pid: number | null } {
  const classes = /WM_CLASS\(STRING\)\s*=\s*"([^"]*)"(?:,\s*"([^"]*)")?/.exec(output);
  const pid = /_NET_WM_PID\(CARDINAL\)\s*=\s*(\d+)/.exec(output);
  return { wmClass: (classes?.[1] ?? '').toLowerCase(), pid: pid?.[1] ? Number(pid[1]) : null };
}

/** Extract the window id from `xprop -root _NET_ACTIVE_WINDOW`. Returns null when no window is active. */
export function parseActiveWindowId(output: string): string | null {
  const id = /window id # (0x[0-9a-fA-F]+)/.exec(output)?.[1];
  if (!id || /^0x0+$/.test(id)) return null;
  return id;
}

export function classifyLinuxForeground(wmClass: string, isSelf: boolean): ForegroundKind {
  if (isSelf) return 'self';
  const cls = wmClass.trim().toLowerCase();
  if (!cls) return 'unknown';
  if (LINUX_ACCESSIBILITY_CLASSES.has(cls)) return 'accessibility';
  if (LINUX_SYSTEM_CLASSES.has(cls)) return 'system_ui';
  return 'other_application';
}

// ----- operating-system versions --------------------------------------------

/** Windows build number from `os.release()` such as "10.0.26200". */
export function windowsBuild(release: string): number | null {
  const build = Number(release.split('.')[2]);
  return Number.isFinite(build) && build > 0 ? build : null;
}

export function describeWindows(release: string): string {
  const build = windowsBuild(release);
  if (build === null) return `Windows ${release}`;
  return `Windows ${build >= 22000 ? '11' : '10'} (build ${build})`;
}

/** Windows 10 version 2004 (build 19041) is the first that can exclude a window from capture. */
export const MIN_WINDOWS_BUILD = 19041;
export const MIN_MACOS_MAJOR = 12;

export function parseOsRelease(text: string): { id: string; versionId: string; name: string } {
  const read = (key: string) => new RegExp(`^${key}=("?)(.*)\\1$`, 'm').exec(text)?.[2] ?? '';
  return { id: read('ID').toLowerCase(), versionId: read('VERSION_ID'), name: read('PRETTY_NAME') || read('NAME') };
}

export const SUPPORTED_LINUX_IDS = new Set(['ubuntu', 'debian', 'fedora']);
