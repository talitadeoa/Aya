// App mark (`APP_ICON`): the pink/blue swirl used for the browser tab, home
// screen and installed app. In-chat Aya uses her mascot avatar (`AVATAR_ICON`).

export const APP_ICON = '/aya-icon.png'
export const AVATAR_ICON = '/aya-avatar.svg'

export function Logo({ size = 26, withWordmark = true }: { size?: number; withWordmark?: boolean }) {
  return (
    <span className="logo" aria-label="Aya">
      <img
        className="logo-avatar"
        src={APP_ICON}
        width={size}
        height={size}
        alt=""
        aria-hidden
        draggable={false}
      />
      {withWordmark && <span className="logo-word">Aya</span>}
    </span>
  )
}
