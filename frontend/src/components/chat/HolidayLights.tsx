// Holiday fairy lights draped in swags across the top of the page (Oct 25–Jan 7).

import type { CSSProperties } from 'react'
import { isHolidaySeason } from '../../lib/holidays'
import './HolidayLights.css'

const COLORS = ['#ff5c7a', '#ffd166', '#7be495', '#6ec8ff', '#ff8fd8', '#b28dff', '#ffa45c']
const SWAGS = 4
const BULBS_PER_SWAG = 4
const WIRE_TOP = 6
// Slightly different sag per swag so the garland feels hung, not mechanical.
const SAG = [78, 84, 74, 80]

const bulbY = (swag: number, t: number) => {
  const control = SAG[swag % SAG.length]
  return (1 - t) * (1 - t) * WIRE_TOP + 2 * (1 - t) * t * control + t * t * WIRE_TOP
}

const WIRE_PATH = Array.from({ length: SWAGS }, (_, swag) => {
  const x0 = (swag / SWAGS) * 1000
  const x1 = ((swag + 1) / SWAGS) * 1000
  const xc = (x0 + x1) / 2
  const yc = SAG[swag % SAG.length]
  return `${swag === 0 ? `M ${x0} ${WIRE_TOP}` : ''} Q ${xc} ${yc} ${x1} ${WIRE_TOP}`
}).join(' ')

const BULBS = Array.from({ length: SWAGS * BULBS_PER_SWAG }, (_, index) => {
  const swag = Math.floor(index / BULBS_PER_SWAG)
  const slot = index % BULBS_PER_SWAG
  const t = (slot + 0.5) / BULBS_PER_SWAG
  const y = bulbY(swag, t)
  return {
    left: `${((swag + t) / SWAGS) * 100}%`,
    top: `${y + 2}px`,
    color: COLORS[index % COLORS.length],
    delay: `${-(index % 7) * 0.17}s`,
  }
})

const ANCHORS = Array.from({ length: SWAGS + 1 }, (_, index) => ({
  left: `${(index / SWAGS) * 100}%`,
}))

export function HolidayLights({ date = new Date() }: { date?: Date }) {
  if (!isHolidaySeason(date)) return null

  return (
    <div className="holiday-lights" aria-hidden>
      <svg viewBox="0 0 1000 64" preserveAspectRatio="none">
        <path className="holiday-wire" d={WIRE_PATH} vectorEffect="non-scaling-stroke" />
      </svg>
      {ANCHORS.map((anchor, index) => (
        <span key={`anchor-${index}`} className="holiday-anchor" style={{ left: anchor.left }} />
      ))}
      {BULBS.map((bulb, index) => (
        <span
          key={index}
          className="holiday-bulb"
          style={
            {
              left: bulb.left,
              top: bulb.top,
              animationDelay: bulb.delay,
              '--bulb-color': bulb.color,
            } as CSSProperties
          }
        />
      ))}
    </div>
  )
}
