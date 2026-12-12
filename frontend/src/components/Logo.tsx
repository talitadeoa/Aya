// Identity mark: the Aya avatar — in the app chrome it follows the theme
// tokens (the accent gradient), and everywhere it stands alone (browser tab,
// home screen, installed app) it uses the same artwork as `public/aya-icon.png`
// so the icon never drifts between surfaces.

export function Logo({ size = 26, withWordmark = true }: { size?: number; withWordmark?: boolean }) {
  return (
    <span className="logo" aria-label="Aya">
      <svg width={size} height={size} viewBox="0 0 64 64" fill="none" aria-hidden>
        <defs>
          <linearGradient id="aya-logo-grad" x1="6" y1="58" x2="58" y2="6" gradientUnits="userSpaceOnUse">
            <stop offset="0" style={{ stopColor: 'var(--accent-1)' }} />
            <stop offset="0.6" style={{ stopColor: 'var(--accent-2)' }} />
            <stop offset="1" style={{ stopColor: 'var(--accent-3, var(--accent-2))' }} />
          </linearGradient>
          <clipPath id="aya-logo-clip">
            <rect x="4" y="4" width="56" height="56" rx="17" />
          </clipPath>
        </defs>

        {/* avatar tile */}
        <rect x="4" y="4" width="56" height="56" rx="17" fill="url(#aya-logo-grad)" />

        {/* inner face plate — gives the mark depth without a second colour */}
        <g clipPath="url(#aya-logo-clip)">
          <ellipse cx="32" cy="46" rx="26" ry="20" fill="var(--bg)" opacity="0.14" />
        </g>

        {/* iris + pupil */}
        <circle cx="32" cy="31" r="13.5" fill="var(--bg)" opacity="0.93" />
        <circle cx="32" cy="31" r="8" fill="url(#aya-logo-grad)" />
        <circle cx="32" cy="31" r="3.4" fill="var(--bg)" opacity="0.95" />

        {/* highlight mote — the "alive" bit */}
        <circle cx="28" cy="26.4" r="2.6" fill="var(--text)" opacity="0.92" />
        <circle cx="47.6" cy="17.2" r="2.8" fill="var(--bg)" opacity="0.7" />
      </svg>
      {withWordmark && <span className="logo-word">Aya</span>}
    </span>
  )
}

/** The standalone app icon (browser tab, home screen, installed app):
 *  `public/aya-icon.png`, the avatar artwork as a single source of truth. */
export const APP_ICON = '/aya-icon.png'
