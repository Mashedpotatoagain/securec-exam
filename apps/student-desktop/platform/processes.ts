/**
 * The catalogue of examination-prohibited applications, and matching.
 *
 * Matching happens on the student's machine against the full process list, but
 * only the matches (a label and a category) are ever reported. The process list
 * itself is discarded. Programs outside this catalogue are never looked at.
 *
 * "Running" is all a process list can show. Whether a remote session or a
 * screen share is actually in progress is not observable for most tools, and
 * the result says so instead of guessing.
 */

import type { CapabilityStatus } from '@securec/shared-types';

import type { ProbeResult, RunningMatch } from './types';

export interface CatalogueEntry {
  id: string;
  label: string;
  category: 'remote_access' | 'screen_sharing' | 'screen_capture';
  /** Process names (lower-case, no extension) of the user-facing application. */
  application: readonly string[];
  /** Background services that exist whenever the product is installed. Not a violation alone. */
  service?: readonly string[];
  /** Helpers that normally run only during an active session or share. */
  activeSession?: readonly string[];
}

export const CATALOGUE: readonly CatalogueEntry[] = [
  { id: 'anydesk', label: 'AnyDesk', category: 'remote_access', application: ['anydesk'] },
  {
    id: 'teamviewer', label: 'TeamViewer', category: 'remote_access',
    application: ['teamviewer', 'teamviewer_desktop'], service: ['teamviewer_service', 'teamviewerd', 'tv_w32', 'tv_x64'],
  },
  { id: 'rustdesk', label: 'RustDesk', category: 'remote_access', application: ['rustdesk'] },
  {
    id: 'chrome_remote_desktop', label: 'Chrome Remote Desktop', category: 'remote_access',
    application: [], service: ['remoting_host', 'chrome-remote-desktop-host', 'chrome-remote-desktop'],
    activeSession: ['remoting_desktop', 'remoting_me2me_host'],
  },
  {
    id: 'microsoft_remote_desktop', label: 'Microsoft Remote Desktop client', category: 'remote_access',
    application: ['mstsc', 'msrdc', 'msrdcw', 'microsoft remote desktop', 'windows app'],
  },
  { id: 'quick_assist', label: 'Quick Assist', category: 'remote_access', application: ['quickassist'] },
  {
    id: 'vnc', label: 'VNC', category: 'remote_access',
    application: ['vncviewer', 'tvnviewer', 'realvnc', 'vnc viewer', 'tigervnc', 'ultravnc'],
    service: ['vncserver', 'winvnc', 'winvnc4', 'tvnserver', 'x11vnc', 'x0vncserver', 'vncserverui', 'wayvnc'],
  },
  { id: 'parsec', label: 'Parsec', category: 'remote_access', application: ['parsecd', 'parsec'] },
  { id: 'splashtop', label: 'Splashtop', category: 'remote_access', application: ['strwinclt', 'splashtop'], service: ['srservice', 'srmanager'] },
  { id: 'apple_screen_sharing', label: 'Screen Sharing', category: 'remote_access', application: ['screen sharing'], activeSession: ['screensharingd'] },
  {
    id: 'zoom', label: 'Zoom', category: 'screen_sharing',
    application: ['zoom', 'zoom.us'], activeSession: ['cpthost', 'zshare'],
  },
  { id: 'teams', label: 'Microsoft Teams', category: 'screen_sharing', application: ['teams', 'ms-teams', 'msteams', 'microsoft teams', 'teams-for-linux'] },
  { id: 'webex', label: 'Webex', category: 'screen_sharing', application: ['webex', 'webexmta', 'ciscowebexstart', 'atmgr', 'cisco webex meetings'] },
  { id: 'skype', label: 'Skype', category: 'screen_sharing', application: ['skype', 'skypeapp', 'skypeforlinux'] },
  { id: 'discord', label: 'Discord', category: 'screen_sharing', application: ['discord', 'discordcanary', 'discordptb'] },
  { id: 'google_meet_app', label: 'Google Meet', category: 'screen_sharing', application: ['google meet'] },
  { id: 'obs', label: 'OBS Studio', category: 'screen_capture', application: ['obs', 'obs64', 'obs32', 'obs-studio'] },
  { id: 'streamlabs', label: 'Streamlabs', category: 'screen_capture', application: ['streamlabs obs', 'streamlabs desktop', 'streamlabs'] },
  { id: 'xsplit', label: 'XSplit', category: 'screen_capture', application: ['xsplit.core', 'xsplitbroadcaster', 'xsplit'] },
  { id: 'bandicam', label: 'Bandicam', category: 'screen_capture', application: ['bandicam', 'bdcam'] },
  { id: 'camtasia', label: 'Camtasia', category: 'screen_capture', application: ['camtasia', 'camtasiastudio', 'camrecorder', 'camtasia 2023', 'camtasia 2024'] },
  { id: 'sharex', label: 'ShareX', category: 'screen_capture', application: ['sharex'] },
  { id: 'screen_recorders', label: 'Screen recorder', category: 'screen_capture', application: ['simplescreenrecorder', 'kazam', 'vokoscreenng', 'screenpal', 'loom', 'quicktime player'] },
];

/** Find catalogue entries among the running processes, limited to the given categories. */
export function matchProhibited(processNames: readonly string[], categories: readonly string[]): RunningMatch[] {
  const running = new Set(processNames);
  const wanted = new Set(categories);
  const matches: RunningMatch[] = [];
  for (const entry of CATALOGUE) {
    if (!wanted.has(entry.category)) continue;
    const has = (names?: readonly string[]) => (names ?? []).some((name) => running.has(name));
    let kind: RunningMatch['kind'] | null = null;
    if (has(entry.activeSession)) kind = 'active_session';
    else if (has(entry.application)) kind = 'application';
    else if (has(entry.service)) kind = 'service';
    if (kind) matches.push({ id: entry.id, label: entry.label, category: entry.category, kind });
  }
  return matches;
}

function join(labels: string[]): string {
  return [...new Set(labels)].join(', ');
}

/**
 * Turn matches for one category group into a capability result.
 *
 * - an active-session helper: POTENTIAL_VIOLATION with a note that a session appears to be in progress;
 * - a running application: POTENTIAL_VIOLATION (the student is asked to close it);
 * - only a background service: UNABLE_TO_VERIFY, because an installed service is not a violation and
 *   the absence of a session cannot be established;
 * - nothing: SUPPORTED_ACTIVE, which means "none of the listed applications is running", not
 *   "no remote access exists".
 */
export function summariseMatches(matches: readonly RunningMatch[], subject: string): ProbeResult {
  const active = matches.filter((m) => m.kind === 'active_session');
  const apps = matches.filter((m) => m.kind === 'application');
  const services = matches.filter((m) => m.kind === 'service');
  const matched = matches.map((m) => m.id);
  if (active.length > 0) {
    return {
      status: 'POTENTIAL_VIOLATION' satisfies CapabilityStatus,
      detail: `${join(active.map((m) => m.label))} appears to have a session in progress. Close it.`,
      data: { matched, kind: 'active_session' },
    };
  }
  if (apps.length > 0) {
    return {
      status: 'POTENTIAL_VIOLATION',
      detail: `Running: ${join(apps.map((m) => m.label))}. Close it before the examination. ` +
        'Whether a session is active cannot be determined.',
      data: { matched, kind: 'application' },
    };
  }
  if (services.length > 0) {
    return {
      status: 'UNABLE_TO_VERIFY',
      detail: `${join(services.map((m) => m.label))} is installed as a background service. ` +
        'That alone is not a violation, but whether a session is active cannot be determined.',
      data: { matched, kind: 'service' },
    };
  }
  return { status: 'SUPPORTED_ACTIVE', detail: `No listed ${subject} application is running.`, data: { matched: [] } };
}

export const REMOTE_CATEGORIES = ['remote_access'] as const;
export const SHARING_CATEGORIES = ['screen_sharing', 'screen_capture'] as const;
