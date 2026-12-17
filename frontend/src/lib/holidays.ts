// Seasonal calendar helpers. Aya's holiday avatar runs from two months before
// Christmas (Oct 25) through Jan 7 inclusive, in the user's local timezone.

export function isHolidaySeason(date: Date = new Date()): boolean {
  const month = date.getMonth() // 0 = January
  const day = date.getDate()
  if (month === 9) return day >= 25 // Oct 25–31
  if (month === 10 || month === 11) return true // November and December
  if (month === 0) return day <= 7 // Jan 1–7
  return false
}
