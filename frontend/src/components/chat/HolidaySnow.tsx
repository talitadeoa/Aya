// Full-screen snow burst for a few seconds when the app opens (Oct 25–Jan 7).

import { useEffect, useState, type CSSProperties } from 'react'
import { isHolidaySeason } from '../../lib/holidays'
import './HolidaySnow.css'

const FLAKES = Array.from({ length: 44 }, (_, index) => {
  const left = (index * 37) % 100
  const size = 3 + (index % 4) * 1.5
  const duration = 3.2 + ((index * 11) % 30) / 10
  const delay = -((index * 17) % 50) / 10
  const drift = (index % 2 === 0 ? 1 : -1) * (20 + ((index * 13) % 80))
  return (
    <span
      key={index}
      className="holiday-snowflake"
      style={
        {
          left: `${left}%`,
          width: size,
          height: size,
          animationDuration: `${duration}s`,
          animationDelay: `${delay}s`,
          '--snow-drift': `${drift}px`,
        } as CSSProperties
      }
    />
  )
})

export function HolidaySnow({
  durationMs = 7000,
  date = new Date(),
}: {
  durationMs?: number
  date?: Date
}) {
  const festive = isHolidaySeason(date)
  const [visible, setVisible] = useState(festive)

  useEffect(() => {
    if (!festive || !visible) return
    const timer = window.setTimeout(() => setVisible(false), durationMs)
    return () => window.clearTimeout(timer)
  }, [festive, visible, durationMs])

  if (!festive || !visible) return null

  return (
    <div className="holiday-snow" aria-hidden>
      {FLAKES}
    </div>
  )
}
