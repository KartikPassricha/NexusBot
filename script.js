/* ==========================================================================
   NEXUS — Official Website Configuration & Interactive Controller
   ========================================================================== */

/**
 * Public website configuration.
 * Customize these values before deploying. Never place bot tokens, API keys,
 * database credentials, or private secrets in client-side JavaScript.
 */
const NEXUS_CONFIG = Object.freeze({
  websiteTitle: 'NEXUS — Multifunctional Discord Bot',
  botName: 'NEXUS',
  botLogoPath: 'Thumbnail.png',
  /**
   * Preserved OAuth2 client ID from the existing site.
   * Append `&permissions=<PERMISSIONS_INT>&scope=bot` before publishing if you
   * want Discord to pre-select server permissions during invite.
   */
  inviteUrl: 'https://discord.com/oauth2/authorize?client_id=1154773392138969210',
  /**
   * Optional community links. Leave blank ('') when not configured yet so
   * placeholder state is shown cleanly instead of dead links.
   */
  supportServerUrl: '',
  githubUrl: '',
  suggestionsUrl: 'https://forms.gle/3t1G1gD6ZY8QPMrc9',
});

/**
 * Command catalog synchronized directly with the Nexus bot codebase
 * (cogs/general.py, cogs/ai_chat.py, cogs/music.py, cogs/moderation.py, cogs/games.py).
 */
const COMMAND_CATALOG = [
  // General
  {
    name: '&help',
    syntax: '&help [--public]',
    category: 'general',
    mode: 'Prefix (&)',
    permission: 'Everyone',
    description: 'Open the 4-page interactive reaction help menu (use --public for shared navigation).',
  },
  {
    name: '&status',
    syntax: '&status',
    category: 'general',
    mode: 'Prefix (&)',
    permission: 'Everyone',
    description: 'Display active status across Music, AutoMod, Games, AI Chat, and 1-hour cleanup.',
  },
  {
    name: '&ping',
    syntax: '&ping',
    category: 'general',
    mode: 'Prefix (&)',
    permission: 'Everyone',
    description: 'Check the bot WebSocket gateway latency and connection quality.',
  },
  {
    name: '&time',
    syntax: '&time',
    category: 'general',
    mode: 'Prefix (&)',
    permission: 'Everyone',
    description: 'Show the current host system date and time.',
  },
  {
    name: '&owner',
    syntax: '&owner',
    category: 'general',
    mode: 'Prefix (&)',
    permission: 'Everyone',
    description: 'View Nexus background and creator information.',
  },
  {
    name: '&suggest',
    syntax: '&suggest',
    category: 'general',
    mode: 'Prefix (&)',
    permission: 'Everyone',
    description: 'Get the link to submit feature ideas and feedback.',
  },

  // AI
  {
    name: '&chat / &ask',
    syntax: '&chat <question>',
    category: 'ai',
    mode: 'Prefix (&)',
    permission: 'Everyone (when AI enabled)',
    description: 'Ask Nexus AI a question (up to 2,000 chars); long answers split cleanly across AI placards.',
  },
  {
    name: '@Nexus <question>',
    syntax: '@Nexus <question>',
    category: 'ai',
    mode: 'Mention',
    permission: 'Everyone (when AI enabled)',
    description: 'Mention Nexus anywhere (or type plain text inside the configured AI channel) to chat.',
  },
  {
    name: '&chatclear',
    syntax: '&chatclear',
    category: 'ai',
    mode: 'Prefix (&)',
    permission: 'Everyone',
    description: 'Clear your in-memory AI conversation context in the current server.',
  },
  {
    name: '&ai',
    syntax: '&ai',
    category: 'ai',
    mode: 'Prefix (&)',
    permission: 'Admin / Manage Messages',
    description: 'Inspect AI enablement status, provider readiness, selected channel, and cleanup permissions.',
  },
  {
    name: '&ai on / &ai off',
    syntax: '&ai on  |  &ai off',
    category: 'ai',
    mode: 'Prefix (&)',
    permission: 'Admin / Manage Messages',
    description: 'Enable or disable AI chat per server (off clears server memory and cancels active replies).',
  },
  {
    name: '&ai channel',
    syntax: '&ai channel [#channel]',
    category: 'ai',
    mode: 'Prefix (&)',
    permission: 'Admin / Manage Messages',
    description: 'Restrict automatic AI chat replies to one channel (also enables 1-hour cleanup there). Omit channel to clear.',
  },

  // Music
  {
    name: 'Direct song name',
    syntax: '<song title or artist>',
    category: 'music',
    mode: 'Direct Query (No Prefix)',
    permission: 'Music Channel + VC',
    description: 'Inside the dedicated music channel, type a song name like "Faded Alan Walker" to search and play automatically.',
  },
  {
    name: 'play',
    syntax: 'play <song/URL>  |  &play <song/URL>',
    category: 'music',
    mode: 'Prefix-Free / &',
    permission: 'Music Channel + VC',
    description: 'Search and queue a track or supported media URL (works with or without the & prefix in the music channel).',
  },
  {
    name: 'join / leave',
    syntax: 'join  |  leave',
    category: 'music',
    mode: 'Prefix-Free / &',
    permission: 'Music Channel + VC',
    description: 'Connect Nexus to your current voice channel or stop playback and disconnect.',
  },
  {
    name: 'skip / pause / resume / stop',
    syntax: 'skip  |  pause  |  resume  |  stop',
    category: 'music',
    mode: 'Prefix-Free / &',
    permission: 'Same VC or Admin',
    description: 'Control active track playback directly without typing any prefix.',
  },
  {
    name: 'queue / nowplaying / np',
    syntax: 'queue  |  nowplaying  |  np',
    category: 'music',
    mode: 'Prefix-Free / &',
    permission: 'Music Channel',
    description: 'Open paginated Queue or interactive Now Playing placards with reaction controls.',
  },
  {
    name: 'remove / clear / shuffle',
    syntax: 'remove <pos>  |  clear  |  shuffle',
    category: 'music',
    mode: 'Prefix-Free / &',
    permission: 'Same VC or Admin',
    description: 'Remove an upcoming track by 1-based index, clear upcoming tracks, or shuffle the queue.',
  },
  {
    name: 'loop',
    syntax: 'loop [song | queue | off]',
    category: 'music',
    mode: 'Prefix-Free / &',
    permission: 'Same VC or Admin',
    description: 'View or set repeat mode for the current song, entire queue, or turn looping off.',
  },
  {
    name: 'volume',
    syntax: 'volume [1-100]',
    category: 'music',
    mode: 'Prefix-Free / &',
    permission: 'Same VC or Admin',
    description: 'Check or adjust real-time playback volume from 1% to 100%.',
  },

  // Playlists
  {
    name: 'playlist create',
    syntax: 'playlist create <name>',
    category: 'playlists',
    mode: 'Prefix-Free / &',
    permission: 'Music Channel',
    description: 'Create an empty SQLite-backed named playlist isolated to the current server.',
  },
  {
    name: 'playlist save',
    syntax: 'playlist save <name> [--replace]',
    category: 'playlists',
    mode: 'Prefix-Free / &',
    permission: 'Music Channel + Owner/Admin',
    description: 'Save the current playing track and queue into a named playlist.',
  },
  {
    name: 'playlist load',
    syntax: 'playlist load <name> [--replace]',
    category: 'playlists',
    mode: 'Prefix-Free / &',
    permission: 'Music Channel + VC',
    description: 'Append a saved playlist to the server queue (or replace queue with --replace), deduplicating tracks.',
  },
  {
    name: 'playlist add / remove',
    syntax: 'playlist add <name> <song>  |  playlist remove <name> <pos>',
    category: 'playlists',
    mode: 'Prefix-Free / &',
    permission: 'Owner / Admin',
    description: 'Resolve and append a track or remove a track at a 1-based position.',
  },
  {
    name: 'playlist show / list',
    syntax: 'playlist show <name>  |  playlist list',
    category: 'playlists',
    mode: 'Prefix-Free / &',
    permission: 'Music Channel',
    description: 'Browse tracks in a named playlist or list server playlists with reaction pagination.',
  },
  {
    name: 'playlist delete',
    syntax: 'playlist delete <name>',
    category: 'playlists',
    mode: 'Prefix-Free / &',
    permission: 'Owner / Admin',
    description: 'Permanently delete a saved server playlist.',
  },
  {
    name: 'Legacy user playlists',
    syntax: '&create_playlist  |  &add_to_playlist <song>  |  &show_playlist  |  &play_playlist [pos]  |  &delete_playlist',
    category: 'playlists',
    mode: 'Prefix (&)',
    permission: 'Music Channel',
    description: 'Preserved JSON per-user playlist commands compatible with pre-upgrade queues.',
  },

  // Moderation
  {
    name: '&kick / &ban',
    syntax: '&kick @member <reason>  |  &ban @member <reason>',
    category: 'moderation',
    mode: 'Prefix (&)',
    permission: 'Kick / Ban Members',
    description: 'Kick or ban a member while attempting a pre-action DM notice and logging audit outcomes.',
  },
  {
    name: '&warnings / &clearwarnings',
    syntax: '&warnings @member  |  &clearwarnings @member',
    category: 'moderation',
    mode: 'Prefix (&)',
    permission: 'Manage Server',
    description: 'View active timestamped AutoMod warnings in the configured window or clear them.',
  },
  {
    name: '&unmute',
    syntax: '&unmute @member',
    category: 'moderation',
    mode: 'Prefix (&)',
    permission: 'Moderate Members',
    description: 'Remove an active native Discord timeout while respecting role hierarchy.',
  },

  // Games
  {
    name: '&truth',
    syntax: '&truth [category]',
    category: 'games',
    mode: 'Prefix (&)',
    permission: 'Everyone (NSFW channel for nsfw)',
    description: 'Generate an ML-trained truth prompt across 9 categories: easy, medium, hard, funny, romantic, dark, spicy, cringe, nsfw.',
  },
  {
    name: '&dare',
    syntax: '&dare [category]',
    category: 'games',
    mode: 'Prefix (&)',
    permission: 'Everyone (NSFW channel for nsfw)',
    description: 'Generate an ML-trained dare prompt across all 9 difficulty and theme categories.',
  },

  // Administration
  {
    name: '&music / &music channel / &music off',
    syntax: '&music  |  &music channel [#channel]  |  &music off',
    category: 'administration',
    mode: 'Prefix (&)',
    permission: 'Manage Server',
    description: 'Configure or clear the server dedicated music channel (enabling prefix-free commands & 1-hour cleanup).',
  },
  {
    name: '&automod',
    syntax: '&automod  |  &automod on/off  |  &automod set <key> <val>',
    category: 'administration',
    mode: 'Prefix (&)',
    permission: 'Manage Server',
    description: 'Configure spam, duplicate, invite, mass mention, warning threshold/window, and timeout duration.',
  },
  {
    name: '&automod log & exemptions',
    syntax: '&automod log [#ch]  |  &automod ignorechannel #ch  |  &automod ignorerole @role',
    category: 'administration',
    mode: 'Prefix (&)',
    permission: 'Manage Server',
    description: 'Set moderation audit log output (metadata only, no message content) and toggle channel/role exemptions.',
  },
  {
    name: '&add_banned_word / &remove_banned_word',
    syntax: '&add_banned_word <words...>  |  &remove_banned_word <words...>',
    category: 'administration',
    mode: 'Prefix (&)',
    permission: 'Manage Server',
    description: 'Manage per-server Unicode-normalized blocked words and phrases (up to 500 entries).',
  },
  {
    name: '&clear_chat',
    syntax: '&clear_chat',
    category: 'administration',
    mode: 'Prefix (&)',
    permission: 'Administrator Only',
    description: 'Confirm and clear non-pinned messages in a configured 1-hour auto-cleanup AI or music channel.',
  },
];

const HELP_PAGES = {
  1: {
    badge: 'Page 1/4',
    title: 'General Commands',
    intro: 'Core utilities and interactive discovery across your Discord server.',
    items: [
      '`&help [--public]` — Open this interactive 4-page command menu',
      '`&ping` — Check WebSocket gateway latency and connection health',
      '`&status` — View active status of Music, AutoMod, Games, AI, and Cleanup',
      '`&time` — Show the current host date and time',
      '`&owner` / `&suggest` — Bot creator background & feature feedback form',
    ],
  },
  2: {
    badge: 'Page 2/4',
    title: 'AI & Utility Commands',
    intro: 'Prefix commands, @Nexus mentions, dedicated AI channels, and 1-hour auto cleanup.',
    items: [
      '`&chat <question>` / `&ask <question>` — Ask Nexus AI directly',
      '`@Nexus <question>` — Mention Nexus anywhere to receive an AI response placard',
      '`#ai-chat` — Type normally without `&` or mentions when configured via `&ai channel`',
      '`&chatclear` — Clear your server-specific AI conversation history (6 turns, 30-min TTL)',
      '`&ai` / `&ai on` / `&ai off` / `&ai channel [#ch]` — Staff configuration + cleanup alerts',
    ],
  },
  3: {
    badge: 'Page 3/4',
    title: 'Music & Playlists',
    intro: 'Inside the dedicated music channel, type commands without `&` or send a song title directly.',
    items: [
      'Direct Song Request — Type `Faded Alan Walker` directly to search and play',
      'Playback — `play <song>`, `join`, `leave`, `skip`, `pause`, `resume`, `stop`',
      'Queue & Controls — `queue`, `nowplaying` (`np`), `remove <pos>`, `clear`, `shuffle`, `loop`, `volume <1-100>`',
      'Named Playlists — `playlist create|save|load|add|remove|show|list|delete`',
      'Legacy Playlists — `&create_playlist`, `&add_to_playlist`, `&show_playlist`, `&play_playlist`, `&delete_playlist`',
    ],
  },
  4: {
    badge: 'Page 4/4',
    title: 'Moderation, Games & Admin',
    intro: 'Rule-based AutoMod, member moderation, server setup, and Truth & Dare ML prompts.',
    items: [
      '`&kick` / `&ban` / `&unmute` / `&warnings` / `&clearwarnings` — Moderation actions & history',
      '`&automod` / `on` / `off` / `set` / `log` / `ignorechannel` / `ignorerole` — AutoMod setup',
      '`&add_banned_word` / `&remove_banned_word` — Blocked word list management',
      '`&music` / `&music channel [#ch]` / `&music off` — Configure dedicated music channel',
      '`&clear_chat` *(Administrator)* — Clear non-pinned messages in configured AI/music channel',
      '`&truth [category]` / `&dare [category]` — 9 categories including channel-gated `nsfw`',
    ],
  },
};

const DEMO_TRACKS = [
  {
    query: 'Faded Alan Walker',
    title: 'Faded',
    artist: 'Alan Walker',
    durationSec: 212,
    durationLabel: '3:32',
    requester: 'Alex',
    artGradient: 'linear-gradient(135deg, #4f46e5, #06b6d4)',
  },
  {
    query: 'Blinding Lights',
    title: 'Blinding Lights',
    artist: 'The Weeknd',
    durationSec: 200,
    durationLabel: '3:20',
    requester: 'Maya',
    artGradient: 'linear-gradient(135deg, #7c3aed, #ec4899)',
  },
  {
    query: 'Interstellar Soundtrack',
    title: 'Interstellar Main Theme (Cornfield Chase)',
    artist: 'Hans Zimmer',
    durationSec: 245,
    durationLabel: '4:05',
    requester: 'Kartik',
    artGradient: 'linear-gradient(135deg, #1d4ed8, #22d3ee)',
  },
];

const AI_DEMO_SCENARIOS = {
  capabilities: {
    prompt: 'What is Nexus capable of?',
    reply:
      "I'm your Discord companion for music, intelligent conversations, moderation, games, and server utilities. In a dedicated music channel, you can even type song names without `play`, save SQLite playlists, use 4-page `&help`, and rely on automated spam filtering plus optional 1-hour channel cleanup.",
    footer: 'Part 1/1 • Reply split safely without truncation • Public channel response',
  },
  music: {
    prompt: 'How do direct song requests work without typing play?',
    reply:
      'Once an administrator sets a channel with `&music channel #music`, typing a track query like `Faded Alan Walker` triggers automatic detection first after checking reserved controls (`skip`, `pause`, `playlist`, `volume`) and filtering casual conversation like `how are you?`.',
    footer: 'Part 1/1 • Prefix-free commands and &play remain supported',
  },
  cleanup: {
    prompt: 'Which channels get cleaned after 1 hour?',
    reply:
      'Only your server-configured AI chat channel (`&ai channel`) and dedicated music channel (`&music channel`). Nexus checks every 5 minutes using Discord message timestamps, skips pinned messages, handles missing permissions gracefully, and never touches unrelated channels.',
    footer: 'Part 1/1 • Requires View Channel, Read Message History, Manage Messages',
  },
};

document.addEventListener('DOMContentLoaded', () => {
  const prefersReducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  applyConfigBindings();
  initThemeToggle();
  initNavigation();
  initSmoothScroll();
  initHeroPreviewTabs();
  initMusicShowcase(prefersReducedMotion);
  initAIShowcase(prefersReducedMotion);
  initCommandExplorer();
  initHelpPreview();
  initFaqAccordion();
  initScrollReveal(prefersReducedMotion);
});

/* ---------------- Configuration Binding ---------------- */
function applyConfigBindings() {
  document.title = NEXUS_CONFIG.websiteTitle;

  document.querySelectorAll('[data-invite-link]').forEach((link) => {
    link.href = NEXUS_CONFIG.inviteUrl;
    link.rel = 'noopener noreferrer';
  });

  document.querySelectorAll('[data-brand-logo]').forEach((img) => {
    img.src = NEXUS_CONFIG.botLogoPath;
  });

  const supportEl = document.querySelector('[data-support-link]');
  if (supportEl) {
    if (NEXUS_CONFIG.supportServerUrl) {
      supportEl.href = NEXUS_CONFIG.supportServerUrl;
      supportEl.textContent = 'Support Server';
      supportEl.removeAttribute('aria-disabled');
    } else {
      supportEl.removeAttribute('href');
      supportEl.setAttribute('aria-disabled', 'true');
      supportEl.textContent = 'Support Server (configure in script.js)';
      supportEl.classList.add('footer-link--placeholder');
    }
  }

  const githubEl = document.querySelector('[data-github-link]');
  if (githubEl) {
    if (NEXUS_CONFIG.githubUrl) {
      githubEl.href = NEXUS_CONFIG.githubUrl;
      githubEl.textContent = 'GitHub Repository';
      githubEl.removeAttribute('aria-disabled');
    } else {
      githubEl.removeAttribute('href');
      githubEl.setAttribute('aria-disabled', 'true');
      githubEl.textContent = 'GitHub Repo (configure in script.js)';
      githubEl.classList.add('footer-link--placeholder');
    }
  }

  const suggestEl = document.querySelector('[data-suggest-link]');
  if (suggestEl && NEXUS_CONFIG.suggestionsUrl) {
    suggestEl.href = NEXUS_CONFIG.suggestionsUrl;
  }
}

/* ---------------- Dark / Light Theme Toggle ---------------- */
function initThemeToggle() {
  const root = document.documentElement;
  const toggleBtn = document.getElementById('theme-toggle');
  const labelEl = document.getElementById('theme-toggle-label');
  const themeColorMeta = document.querySelector('meta[name="theme-color"]');

  const setTheme = (theme, persist = false) => {
    const resolved = theme === 'light' ? 'light' : 'dark';
    root.dataset.theme = resolved;
    if (toggleBtn) {
      const nextLabel = resolved === 'dark' ? 'Light Mode' : 'Dark Mode';
      toggleBtn.setAttribute('aria-pressed', String(resolved === 'light'));
      toggleBtn.setAttribute('aria-label', `Switch to ${nextLabel}`);
      if (labelEl) {
        labelEl.textContent = nextLabel;
      }
    }
    if (themeColorMeta) {
      themeColorMeta.setAttribute('content', resolved === 'light' ? '#f4f7fc' : '#060914');
    }
    if (persist) {
      try {
        localStorage.setItem('nexus-theme', resolved);
      } catch {
        // Storage may be unavailable in restricted contexts.
      }
    }
  };

  let initial = root.dataset.theme || 'dark';
  try {
    const saved = localStorage.getItem('nexus-theme');
    if (saved === 'light' || saved === 'dark') {
      initial = saved;
    }
  } catch {
    // Ignore storage error and fall back to default dark theme.
  }
  setTheme(initial, false);

  if (toggleBtn) {
    toggleBtn.addEventListener('click', () => {
      const current = root.dataset.theme === 'light' ? 'light' : 'dark';
      setTheme(current === 'dark' ? 'light' : 'dark', true);
    });
  }
}

/* ---------------- Sticky Header & Mobile Hamburger ---------------- */
function initNavigation() {
  const header = document.getElementById('site-header');
  const menuToggle = document.getElementById('nav-toggle');
  const navDrawer = document.getElementById('nav-menu');
  const navLinks = Array.from(document.querySelectorAll('.nav-link'));

  const setMenuOpen = (isOpen) => {
    if (!menuToggle || !navDrawer) return;
    menuToggle.setAttribute('aria-expanded', String(isOpen));
    menuToggle.setAttribute('aria-label', isOpen ? 'Close navigation menu' : 'Open navigation menu');
    navDrawer.classList.toggle('is-open', isOpen);
    document.body.classList.toggle('nav-open', isOpen);
  };

  if (menuToggle && navDrawer) {
    menuToggle.addEventListener('click', () => {
      const currentlyOpen = menuToggle.getAttribute('aria-expanded') === 'true';
      setMenuOpen(!currentlyOpen);
    });

    navDrawer.querySelectorAll('a').forEach((link) => {
      link.addEventListener('click', () => setMenuOpen(false));
    });

    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape' && menuToggle.getAttribute('aria-expanded') === 'true') {
        setMenuOpen(false);
        menuToggle.focus();
      }
    });

    window.addEventListener('resize', () => {
      if (window.innerWidth > 960) {
        setMenuOpen(false);
      }
    });
  }

  const onScroll = () => {
    if (header) {
      header.classList.toggle('is-scrolled', window.scrollY > 16);
    }
  };
  onScroll();
  window.addEventListener('scroll', onScroll, { passive: true });

  // Active nav section tracking
  const sections = navLinks
    .map((link) => {
      const id = link.getAttribute('href');
      return id && id.startsWith('#') ? document.querySelector(id) : null;
    })
    .filter(Boolean);

  if ('IntersectionObserver' in window && sections.length) {
    const observer = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) {
            const targetHref = `#${entry.target.id}`;
            navLinks.forEach((link) => {
              link.classList.toggle('is-active', link.getAttribute('href') === targetHref);
            });
          }
        });
      },
      { rootMargin: '-35% 0px -55% 0px' }
    );
    sections.forEach((sec) => observer.observe(sec));
  }
}

/* ---------------- Smooth Scrolling (Preserved & Guarded) ---------------- */
function initSmoothScroll() {
  document.querySelectorAll('a[href^="#"]').forEach((anchor) => {
    anchor.addEventListener('click', function (e) {
      const href = this.getAttribute('href');
      if (!href || href === '#') return;
      const target = document.querySelector(href);
      if (!target) return;
      e.preventDefault();
      target.scrollIntoView({ behavior: 'smooth' });
    });
  });
}

/* ---------------- Hero Interactive Preview Switcher ---------------- */
function initHeroPreviewTabs() {
  const buttons = document.querySelectorAll('[data-hero-tab]');
  const panels = document.querySelectorAll('[data-hero-panel]');
  if (!buttons.length || !panels.length) return;

  buttons.forEach((btn) => {
    btn.addEventListener('click', () => {
      const target = btn.dataset.heroTab;
      buttons.forEach((b) => {
        const active = b.dataset.heroTab === target;
        b.classList.toggle('is-active', active);
        b.setAttribute('aria-selected', String(active));
      });
      panels.forEach((panel) => {
        const active = panel.dataset.heroPanel === target;
        panel.hidden = !active;
        panel.classList.toggle('is-active', active);
      });
    });
  });
}

/* ---------------- Music Showcase Interactive Demo ---------------- */
function initMusicShowcase(prefersReducedMotion) {
  const card = document.getElementById('music-demo-card');
  if (!card) return;

  let trackIndex = 0;
  let playing = true;
  let loopModes = ['Off', 'Song', 'Queue'];
  let loopIndex = 0;
  let elapsed = 102;
  let volume = 85;
  let showQueue = false;
  let queueOrder = [1, 2];

  const artEl = document.getElementById('demo-track-art');
  const titleEl = document.getElementById('demo-track-title');
  const artistEl = document.getElementById('demo-track-artist');
  const reqEl = document.getElementById('demo-track-requester');
  const statusEl = document.getElementById('demo-playback-status');
  const loopEl = document.getElementById('demo-loop-mode');
  const volEl = document.getElementById('demo-volume-level');
  const elapsedEl = document.getElementById('demo-time-elapsed');
  const totalEl = document.getElementById('demo-time-total');
  const progressBar = document.getElementById('demo-progress-fill');
  const queueDrawer = document.getElementById('demo-queue-drawer');
  const queueListEl = document.getElementById('demo-queue-list');
  const requestQueryEl = document.getElementById('demo-request-query');
  const requestNoteEl = document.getElementById('demo-request-note');
  const playPauseBtn = document.getElementById('demo-btn-playpause');
  const queueBtn = document.getElementById('demo-btn-queue');

  const formatTime = (sec) => {
    const mins = Math.floor(sec / 60);
    const rem = Math.floor(sec % 60);
    return `${mins}:${rem < 10 ? '0' : ''}${rem}`;
  };

  const render = () => {
    const current = DEMO_TRACKS[trackIndex];
    if (artEl) artEl.style.background = current.artGradient;
    if (titleEl) titleEl.textContent = current.title;
    if (artistEl) artistEl.textContent = current.artist;
    if (reqEl) reqEl.textContent = current.requester;
    if (statusEl) statusEl.textContent = playing ? 'Playing' : 'Paused';
    if (loopEl) loopEl.textContent = loopModes[loopIndex];
    if (volEl) volEl.textContent = `${volume}%`;
    if (totalEl) totalEl.textContent = current.durationLabel;
    if (elapsedEl) elapsedEl.textContent = formatTime(elapsed);
    if (progressBar) {
      const pct = Math.min(100, Math.round((elapsed / current.durationSec) * 100));
      progressBar.style.width = `${pct}%`;
    }
    if (requestQueryEl) requestQueryEl.textContent = current.query;
    if (playPauseBtn) {
      playPauseBtn.setAttribute('aria-pressed', String(!playing));
      playPauseBtn.setAttribute('aria-label', playing ? 'Pause demo playback' : 'Resume demo playback');
      playPauseBtn.textContent = playing ? '⏯️ Pause' : '▶️ Resume';
    }
    if (queueBtn) {
      queueBtn.setAttribute('aria-expanded', String(showQueue));
    }
    if (queueDrawer && queueListEl) {
      queueDrawer.hidden = !showQueue;
      queueListEl.innerHTML = queueOrder
        .map((idx, pos) => {
          const item = DEMO_TRACKS[idx];
          return `<li><span>#${pos + 1}</span> <strong>${item.title}</strong> — ${item.artist} <em>(${item.durationLabel})</em></li>`;
        })
        .join('');
    }
  };

  const selectTrack = (newIdx, sourceLabel) => {
    trackIndex = newIdx;
    elapsed = sourceLabel === 'chip' ? 0 : 38;
    playing = true;
    queueOrder = DEMO_TRACKS.map((_, i) => i).filter((i) => i !== trackIndex);
    if (requestNoteEl) {
      requestNoteEl.textContent = `Detected plain-text query "${DEMO_TRACKS[trackIndex].query}" — resolved and playing`;
    }
    render();
  };

  if (playPauseBtn) {
    playPauseBtn.addEventListener('click', () => {
      playing = !playing;
      if (requestNoteEl) requestNoteEl.textContent = playing ? 'Playback resumed (demo)' : 'Playback paused (demo)';
      render();
    });
  }

  const skipBtn = document.getElementById('demo-btn-skip');
  if (skipBtn) {
    skipBtn.addEventListener('click', () => {
      const next = queueOrder.length ? queueOrder[0] : (trackIndex + 1) % DEMO_TRACKS.length;
      selectTrack(next, 'skip');
      if (requestNoteEl) requestNoteEl.textContent = 'Skipped to next queued track (demo)';
    });
  }

  const loopBtn = document.getElementById('demo-btn-loop');
  if (loopBtn) {
    loopBtn.addEventListener('click', () => {
      loopIndex = (loopIndex + 1) % loopModes.length;
      if (requestNoteEl) requestNoteEl.textContent = `Loop mode set to ${loopModes[loopIndex]} (demo)`;
      render();
    });
  }

  const shuffleBtn = document.getElementById('demo-btn-shuffle');
  if (shuffleBtn) {
    shuffleBtn.addEventListener('click', () => {
      queueOrder = [...queueOrder].reverse();
      showQueue = true;
      if (requestNoteEl) requestNoteEl.textContent = 'Upcoming queue shuffled (demo)';
      render();
    });
  }

  const volDownBtn = document.getElementById('demo-btn-voldown');
  if (volDownBtn) {
    volDownBtn.addEventListener('click', () => {
      volume = Math.max(10, volume - 10);
      render();
    });
  }

  const volUpBtn = document.getElementById('demo-btn-volup');
  if (volUpBtn) {
    volUpBtn.addEventListener('click', () => {
      volume = Math.min(100, volume + 10);
      render();
    });
  }

  if (queueBtn) {
    queueBtn.addEventListener('click', () => {
      showQueue = !showQueue;
      render();
    });
  }

  document.querySelectorAll('[data-demo-query]').forEach((chip) => {
    chip.addEventListener('click', () => {
      const idx = Number(chip.dataset.demoQuery);
      if (!Number.isNaN(idx) && DEMO_TRACKS[idx]) {
        selectTrack(idx, 'chip');
        document.querySelectorAll('[data-demo-query]').forEach((c) => {
          c.classList.toggle('is-active', c === chip);
        });
      }
    });
  });

  if (!prefersReducedMotion) {
    window.setInterval(() => {
      if (!playing) return;
      const current = DEMO_TRACKS[trackIndex];
      elapsed += 1;
      if (elapsed >= current.durationSec) {
        elapsed = 0;
        if (loopModes[loopIndex] === 'Queue') {
          trackIndex = (trackIndex + 1) % DEMO_TRACKS.length;
        }
      }
      if (elapsedEl) elapsedEl.textContent = formatTime(elapsed);
      if (progressBar) {
        const pct = Math.min(100, Math.round((elapsed / current.durationSec) * 100));
        progressBar.style.width = `${pct}%`;
      }
    }, 1000);
  }

  render();
}

/* ---------------- AI Showcase Interactive Demo ---------------- */
function initAIShowcase(prefersReducedMotion) {
  const userTextEl = document.getElementById('ai-demo-user-text');
  const replyTextEl = document.getElementById('ai-demo-reply-text');
  const footerTextEl = document.getElementById('ai-demo-footer-text');
  const promptButtons = document.querySelectorAll('[data-ai-scenario]');
  if (!userTextEl || !replyTextEl || !promptButtons.length) return;

  let timerId = null;

  const showScenario = (key) => {
    const scenario = AI_DEMO_SCENARIOS[key];
    if (!scenario) return;
    if (timerId) {
      window.clearTimeout(timerId);
      timerId = null;
    }

    promptButtons.forEach((btn) => {
      btn.classList.toggle('is-active', btn.dataset.aiScenario === key);
    });
    userTextEl.textContent = scenario.prompt;
    if (footerTextEl) footerTextEl.textContent = scenario.footer;

    if (prefersReducedMotion) {
      replyTextEl.textContent = scenario.reply;
      replyTextEl.classList.remove('is-typing');
      return;
    }

    replyTextEl.classList.add('is-typing');
    replyTextEl.textContent = 'Thinking...';
    timerId = window.setTimeout(() => {
      replyTextEl.classList.remove('is-typing');
      replyTextEl.textContent = scenario.reply;
    }, 320);
  };

  promptButtons.forEach((btn) => {
    btn.addEventListener('click', () => showScenario(btn.dataset.aiScenario));
  });

  showScenario('capabilities');
}

/* ---------------- Commands Filter & Search ---------------- */
function initCommandExplorer() {
  const grid = document.getElementById('commands-grid');
  const tabs = document.querySelectorAll('[data-cmd-category]');
  const searchInput = document.getElementById('command-search');
  const countEl = document.getElementById('commands-count');
  if (!grid || !tabs.length) return;

  let activeCategory = 'all';
  let searchTerm = '';

  const escapeHtml = (str) =>
    str
      .replaceAll('&', '&amp;')
      .replaceAll('<', '&lt;')
      .replaceAll('>', '&gt;');

  const renderCommands = () => {
    const query = searchTerm.trim().toLowerCase();
    const filtered = COMMAND_CATALOG.filter((cmd) => {
      const catMatch = activeCategory === 'all' || cmd.category === activeCategory;
      if (!catMatch) return false;
      if (!query) return true;
      return (
        cmd.name.toLowerCase().includes(query) ||
        cmd.syntax.toLowerCase().includes(query) ||
        cmd.description.toLowerCase().includes(query) ||
        cmd.category.toLowerCase().includes(query)
      );
    });

    if (countEl) {
      countEl.textContent = `Showing ${filtered.length} of ${COMMAND_CATALOG.length} documented command entries`;
    }

    if (!filtered.length) {
      grid.innerHTML =
        '<div class="empty-state">No matching commands found. Try another keyword or clear your filter.</div>';
      return;
    }

    grid.innerHTML = filtered
      .map(
        (cmd) => `
      <article class="command-card">
        <div class="command-card__top">
          <h3 class="command-card__name">${escapeHtml(cmd.name)}</h3>
          <span class="badge badge--mode">${escapeHtml(cmd.mode)}</span>
        </div>
        <pre class="command-card__syntax"><code>${escapeHtml(cmd.syntax)}</code></pre>
        <p class="command-card__desc">${escapeHtml(cmd.description)}</p>
        <div class="command-card__meta">
          <span class="badge badge--cat">${escapeHtml(cmd.category)}</span>
          <span class="badge badge--perm">${escapeHtml(cmd.permission)}</span>
        </div>
      </article>
    `
      )
      .join('');
  };

  tabs.forEach((tab) => {
    tab.addEventListener('click', () => {
      activeCategory = tab.dataset.cmdCategory || 'all';
      tabs.forEach((t) => {
        const isActive = t === tab;
        t.classList.toggle('is-active', isActive);
        t.setAttribute('aria-selected', String(isActive));
      });
      renderCommands();
    });
  });

  if (searchInput) {
    searchInput.addEventListener('input', (e) => {
      searchTerm = e.target.value || '';
      renderCommands();
    });
  }

  renderCommands();
}

/* ---------------- Interactive 4-Page Help Preview ---------------- */
function initHelpPreview() {
  const titleEl = document.getElementById('help-page-title');
  const introEl = document.getElementById('help-page-intro');
  const listEl = document.getElementById('help-page-list');
  const badgeEl = document.getElementById('help-page-badge');
  const prevBtn = document.getElementById('help-prev-btn');
  const nextBtn = document.getElementById('help-next-btn');
  const homeBtn = document.getElementById('help-home-btn');
  const pageButtons = document.querySelectorAll('[data-help-page]');
  if (!titleEl || !listEl) return;

  let currentPage = 1;

  const escapeHtml = (str) =>
    str
      .replaceAll('&', '&amp;')
      .replaceAll('<', '&lt;')
      .replaceAll('>', '&gt;')
      .replace(/`([^`]+)`/g, '<code>$1</code>');

  const renderHelp = () => {
    const data = HELP_PAGES[currentPage];
    if (badgeEl) badgeEl.textContent = data.badge;
    titleEl.textContent = data.title;
    if (introEl) introEl.textContent = data.intro;
    listEl.innerHTML = data.items.map((item) => `<li>${escapeHtml(item)}</li>`).join('');
    pageButtons.forEach((b) => {
      b.classList.toggle('is-active', Number(b.dataset.helpPage) === currentPage);
    });
  };

  if (prevBtn) {
    prevBtn.addEventListener('click', () => {
      currentPage = Math.max(1, currentPage - 1);
      renderHelp();
    });
  }
  if (nextBtn) {
    nextBtn.addEventListener('click', () => {
      currentPage = Math.min(4, currentPage + 1);
      renderHelp();
    });
  }
  if (homeBtn) {
    homeBtn.addEventListener('click', () => {
      currentPage = 1;
      renderHelp();
    });
  }
  pageButtons.forEach((btn) => {
    btn.addEventListener('click', () => {
      currentPage = Number(btn.dataset.helpPage) || 1;
      renderHelp();
    });
  });

  renderHelp();
}

/* ---------------- Accessible FAQ Accordion ---------------- */
function initFaqAccordion() {
  const items = document.querySelectorAll('.faq-item');
  if (!items.length) return;

  items.forEach((item) => {
    const trigger = item.querySelector('.faq-trigger');
    const panel = item.querySelector('.faq-panel');
    if (!trigger || !panel) return;

    trigger.addEventListener('click', () => {
      const expanded = trigger.getAttribute('aria-expanded') === 'true';
      // Close siblings for clean reading
      items.forEach((other) => {
        const oBtn = other.querySelector('.faq-trigger');
        const oPanel = other.querySelector('.faq-panel');
        if (oBtn && oPanel) {
          oBtn.setAttribute('aria-expanded', 'false');
          other.classList.remove('is-open');
          oPanel.hidden = true;
        }
      });

      if (!expanded) {
        trigger.setAttribute('aria-expanded', 'true');
        item.classList.add('is-open');
        panel.hidden = false;
      }
    });
  });
}

/* ---------------- Scroll Reveal Animations ---------------- */
function initScrollReveal(prefersReducedMotion) {
  const revealEls = document.querySelectorAll('[data-reveal]');
  if (!revealEls.length) return;

  if (prefersReducedMotion || !('IntersectionObserver' in window)) {
    revealEls.forEach((el) => el.classList.add('is-visible'));
    return;
  }

  const observer = new IntersectionObserver(
    (entries, obs) => {
      entries.forEach((entry) => {
        if (entry.isIntersecting) {
          entry.target.classList.add('is-visible');
          obs.unobserve(entry.target);
        }
      });
    },
    { threshold: 0.08, rootMargin: '0px 0px -40px 0px' }
  );

  revealEls.forEach((el) => observer.observe(el));
}
