// Line icons (24 x 24, drawn with the current text colour).
const s = (body) => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${body}</svg>`;

export const icons = {
  light: s('<path d="M9 18h6M10 21h4"/><path d="M12 3a6 6 0 0 0-3.6 10.8c.7.6 1.1 1.4 1.1 2.2h5c0-.8.4-1.6 1.1-2.2A6 6 0 0 0 12 3z"/>'),
  lamp: s('<path d="M8 3h8l3 8H5z"/><path d="M12 11v8M8 21h8"/>'),
  ac: s('<path d="M12 2v20M4.9 6.5l14.2 11M19.1 6.5 4.9 17.5"/><path d="m9.5 3.5 2.5 2 2.5-2M9.5 20.5l2.5-2 2.5 2"/>'),
  curtain: s('<path d="M3 3h18"/><path d="M5 3v18c2-1 3-4 3-9S7 4 5 3zM19 3v18c-2-1-3-4-3-9s1-8 3-9z"/>'),
  voice_spot: s('<rect x="9" y="2.5" width="6" height="11" rx="3"/><path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21M8.5 21h7"/>'),
  home: s('<path d="M3 10.5 12 3l9 7.5"/><path d="M5 9v11h14V9"/><path d="M10 20v-6h4v6"/>'),
  rooms: s('<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M3 12h9M12 3v18M12 15h9"/>'),
  upload: s('<path d="M12 16V4M7 9l5-5 5 5"/><path d="M4 16v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3"/>'),
  walk: s('<circle cx="13" cy="4.2" r="1.7"/><path d="M12.5 8.5 9 10.5l-1 3.5M12.5 8.5l-1 6 3.5 3 1 4M11.5 14.5 10 18l-3 3.5M12.5 8.5l2 3 3 1"/>'),
  close: s('<path d="M6 6l12 12M18 6 6 18"/>'),
  plus: s('<path d="M12 5v14M5 12h14"/>'),
  pencil: s('<path d="M4 20h4L19 9l-4-4L4 16z"/>'),
  more: s('<path d="M9 6l6 6-6 6"/>'),
  back: s('<path d="M15 6l-6 6 6 6"/>'),
  info: s('<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/>'),
  file: s('<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/>'),
  check: s('<path d="M5 12.5l4.5 4.5L19 7.5"/>'),
  trash: s('<path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/>'),
};

export const CATEGORY = {
  light: { label: 'Light', plural: 'Lights' },
  lamp: { label: 'Lamp', plural: 'Lamps' },
  ac: { label: 'AC', plural: 'AC' },
  curtain: { label: 'Curtain', plural: 'Curtains' },
  voice_spot: { label: 'Voice spot', plural: 'Voice spots' },
};
