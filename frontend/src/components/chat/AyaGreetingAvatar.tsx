// The animated Aya avatar shown above the "Bom te ver" greetings (chat and
// overview): a round lilac/cream little bird with fluttering wings, moving eyes
// and blinking. During the holiday window (Oct 25–Jan 7) she also wears a Santa
// hat. Fairy lights live at the top of the page and snow falls full-screen.

import { isHolidaySeason } from '../../lib/holidays'
import './AyaGreetingAvatar.css'

export function AyaGreetingAvatar({ date = new Date() }: { date?: Date }) {
  const festive = isHolidaySeason(date)

  return (
    <div className={`aya-greeting-avatar${festive ? ' festive' : ''}`}>
      <svg className="aya-avatar-svg" viewBox="0 0 200 175" role="img" aria-label="Aya">
        <defs>
          <radialGradient id="aya-body-grad" cx="42%" cy="28%" r="82%">
            <stop offset="0%" stopColor="#ffffff" />
            <stop offset="55%" stopColor="#f8f0ff" />
            <stop offset="100%" stopColor="#d8beff" />
          </radialGradient>
          <linearGradient id="aya-wing-grad" x1="0%" y1="0%" x2="100%" y2="100%">
            <stop offset="0" stopColor="#ffffff" stopOpacity="0.96" />
            <stop offset="0.55" stopColor="#d9c4ff" stopOpacity="0.75" />
            <stop offset="1" stopColor="#a77bff" stopOpacity="0.5" />
          </linearGradient>
          <linearGradient id="aya-tail-grad" x1="24" y1="158" x2="80" y2="118" gradientUnits="userSpaceOnUse">
            <stop offset="0" stopColor="#ffa6d8" />
            <stop offset="0.55" stopColor="#c4a7ff" />
            <stop offset="1" stopColor="#8d63ff" />
          </linearGradient>
          <linearGradient id="aya-beak-grad" x1="90" y1="82" x2="110" y2="100" gradientUnits="userSpaceOnUse">
            <stop offset="0" stopColor="#ffe29a" />
            <stop offset="0.65" stopColor="#f2b94b" />
            <stop offset="1" stopColor="#d9932e" />
          </linearGradient>
          <linearGradient id="aya-gorget-grad" x1="84" y1="105" x2="116" y2="121" gradientUnits="userSpaceOnUse">
            <stop offset="0" stopColor="#7be4d0" />
            <stop offset="0.55" stopColor="#ff9fd0" />
            <stop offset="1" stopColor="#b28dff" />
          </linearGradient>
          <linearGradient id="aya-hat-grad" x1="78" y1="46" x2="136" y2="16" gradientUnits="userSpaceOnUse">
            <stop offset="0" stopColor="#ff7c90" />
            <stop offset="1" stopColor="#d42048" />
          </linearGradient>
        </defs>

        <g className="aya-bird">
          {/* little tail fan */}
          <g className="aya-tail" aria-hidden>
            <path
              d="M62 118 C46 120 34 128 28 138 C40 140 56 134 68 126 Z"
              fill="url(#aya-tail-grad)"
              stroke="#c9b0ff"
              strokeWidth="0.8"
            />
            <path
              d="M64 126 C48 134 38 146 34 156 C48 154 62 144 74 132 Z"
              fill="url(#aya-tail-grad)"
              stroke="#c9b0ff"
              strokeWidth="0.8"
            />
            <path
              d="M72 132 C64 142 58 152 56 160 C68 156 78 144 84 134 Z"
              fill="url(#aya-tail-grad)"
              stroke="#c9b0ff"
              strokeWidth="0.8"
            />
          </g>

          {/* chubby body with soft cream belly */}
          <ellipse cx="100" cy="102" rx="48" ry="44" fill="url(#aya-body-grad)" />
          <ellipse cx="100" cy="114" rx="31" ry="24" fill="#fff7ea" opacity="0.7" />

          {/* tiny feet */}
          <g aria-hidden stroke="#f2b94b" strokeWidth="2.6" strokeLinecap="round" fill="none">
            <path d="M89 143 L89 152 M89 152 L83 155 M89 152 L89 157 M89 152 L95 155" />
            <path d="M111 143 L111 152 M111 152 L105 155 M111 152 L111 157 M111 152 L117 155" />
          </g>

          {/* wings */}
          <g className="aya-wing aya-wing-left" aria-hidden>
            <path
              d="M62 92 C48 78 30 70 18 76 C22 92 38 108 60 112 Z"
              fill="url(#aya-wing-grad)"
              stroke="#d9c8ff"
              strokeWidth="1.2"
            />
            <path
              d="M54 94 C44 86 34 81 25 80"
              fill="none"
              stroke="#ffffff"
              strokeWidth="1.2"
              strokeLinecap="round"
              opacity="0.6"
            />
            <path
              d="M54 102 C45 98 37 94 30 89"
              fill="none"
              stroke="#ffffff"
              strokeWidth="1"
              strokeLinecap="round"
              opacity="0.4"
            />
          </g>
          <g className="aya-wing aya-wing-right" aria-hidden>
            <path
              d="M138 92 C152 78 170 70 182 76 C178 92 162 108 140 112 Z"
              fill="url(#aya-wing-grad)"
              stroke="#d9c8ff"
              strokeWidth="1.2"
            />
            <path
              d="M146 94 C156 86 166 81 175 80"
              fill="none"
              stroke="#ffffff"
              strokeWidth="1.2"
              strokeLinecap="round"
              opacity="0.6"
            />
            <path
              d="M146 102 C155 98 163 94 170 89"
              fill="none"
              stroke="#ffffff"
              strokeWidth="1"
              strokeLinecap="round"
              opacity="0.4"
            />
          </g>

          {/* round head */}
          <circle cx="100" cy="73" r="37" fill="url(#aya-body-grad)" />

          {/* crest tuft */}
          <path d="M90 41 C84 30 84 22 90 17 C96 24 98 33 98 42 Z" fill="#b894ff" opacity="0.9" />
          <path d="M101 40 C101 28 105 20 111 17 C115 25 113 35 109 43 Z" fill="#ff9fd0" opacity="0.82" />

          {/* rosy cheeks */}
          <ellipse cx="67" cy="92" rx="7.2" ry="4.2" fill="#ff9fc7" opacity="0.5" />
          <ellipse cx="133" cy="92" rx="7.2" ry="4.2" fill="#ff9fc7" opacity="0.5" />

          {/* shiny eyes: outer group looks around, inner group blinks */}
          <g className="aya-eye-look">
            <g className="aya-eye-blink">
              <ellipse cx="84" cy="78" rx="6" ry="7.4" fill="#2b1638" />
              <circle cx="81.8" cy="75.4" r="2.2" fill="#fff" opacity="0.9" />
              <circle cx="86.3" cy="80.6" r="1" fill="#fff" opacity="0.55" />
            </g>
          </g>
          <g className="aya-eye-look">
            <g className="aya-eye-blink">
              <ellipse cx="116" cy="78" rx="6" ry="7.4" fill="#2b1638" />
              <circle cx="113.8" cy="75.4" r="2.2" fill="#fff" opacity="0.9" />
              <circle cx="118.3" cy="80.6" r="1" fill="#fff" opacity="0.55" />
            </g>
          </g>

          {/* short, rounded beak */}
          <path
            d="M91 87 C94 83 98 82 100 82 C102 82 106 83 109 87 C106 92 102 97 100 98 C98 97 94 92 91 87 Z"
            fill="url(#aya-beak-grad)"
          />
          <ellipse cx="98" cy="86.2" rx="3.2" ry="1.5" fill="#fff" opacity="0.55" transform="rotate(-12 98 86.2)" />

          {/* iridescent bow tie */}
          <g className="aya-gorget">
            <path
              d="M100 113 C93 107 85 105 82 111 C84 117 93 118 100 113 Z"
              fill="url(#aya-gorget-grad)"
            />
            <path
              d="M100 113 C107 107 115 105 118 111 C116 117 107 118 100 113 Z"
              fill="url(#aya-gorget-grad)"
            />
            <circle cx="100" cy="113" r="3.4" fill="#f6e9ff" stroke="#c9b0ff" strokeWidth="0.8" />
          </g>

          {/* sparkles */}
          <path
            className="aya-sparkle"
            d="M170 46 l2.6 7 7 2.6 -7 2.6 -2.6 7 -2.6 -7 -7 -2.6 7 -2.6 z"
            fill="#ffd166"
          />
          <path
            className="aya-sparkle"
            d="M28 48 l1.7 4.6 4.6 1.7 -4.6 1.7 -1.7 4.6 -1.7 -4.6 -4.6 -1.7 4.6 -1.7 z"
            fill="#ffd166"
            opacity="0.7"
            style={{ animationDelay: '-1.1s' }}
          />

          {festive && (
            <g className="aya-santa-hat" aria-hidden>
              <path
                d="M76 46 C80 30 92 16 112 12 C126 9 138 17 139 30 C140 39 134 46 126 50 C110 55 90 53 76 46 Z"
                fill="url(#aya-hat-grad)"
              />
              <path
                d="M86 30 C92 21 100 16 110 14"
                fill="none"
                stroke="#ffb3be"
                strokeWidth="2.4"
                strokeLinecap="round"
                opacity="0.65"
              />
              <path
                d="M70 47 Q102 36 136 44"
                fill="none"
                stroke="#fff7fb"
                strokeWidth="9.5"
                strokeLinecap="round"
              />
              <circle cx="141" cy="21" r="8" fill="#fff7fb" />
              <circle cx="138" cy="18" r="2.8" fill="#fff" opacity="0.85" />
            </g>
          )}
        </g>
      </svg>
    </div>
  )
}
