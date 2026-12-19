import type { CSSProperties } from 'react'

const GOLD = '#FFF3D1'
const WHITE = '#FFFFFF'
const TWINKLE_ICONS = ['spark', 'star', 'park', 'redeem']

export interface Accent {
  key: string
  kind: 'flake' | 'twinkle' | 'dot'
  icon?: string
  className: string
  style: CSSProperties & Record<'--sway', string>
}

const rand = (min: number, max: number) => Math.random() * (max - min) + min

/** Same mix as the samples' scatterFestiveAccents(): 28 flakes, 16 twinkles, 48 dots. */
export function makeAccents(counts = { flakes: 28, twinkles: 16, dots: 48 }): Accent[] {
  const out: Accent[] = []
  for (let i = 0; i < counts.flakes; i++) {
    const duration = rand(8, 16)
    out.push({
      key: `f${i}`,
      kind: 'flake',
      icon: 'ac_unit',
      className: 'material-symbols-outlined absolute select-none snow-fall',
      style: {
        left: `${rand(1, 99).toFixed(2)}%`,
        top: 0,
        fontSize: `${Math.floor(rand(13, 27))}px`,
        opacity: Number(rand(0.2, 0.6).toFixed(2)),
        color: Math.random() < 0.2 ? GOLD : WHITE,
        animationDuration: `${duration.toFixed(2)}s`,
        animationDelay: `${(-Math.random() * duration).toFixed(2)}s`,
        '--sway': `${Math.floor(rand(-22, 22))}px`,
      },
    })
  }
  for (let i = 0; i < counts.twinkles; i++) {
    const icon = TWINKLE_ICONS[Math.floor(Math.random() * TWINKLE_ICONS.length)]
    const gold = icon === 'spark' || icon === 'star' || Math.random() < 0.4
    out.push({
      key: `t${i}`,
      kind: 'twinkle',
      icon,
      className: `material-symbols-outlined absolute select-none ${i % 2 === 0 ? 'twinkle-dot' : 'twinkle-dot-delay'}`,
      style: {
        left: `${rand(2, 98).toFixed(2)}%`,
        top: `${rand(2, 98).toFixed(2)}%`,
        fontSize: `${Math.floor(rand(14, 28))}px`,
        opacity: Number(rand(0.18, 0.58).toFixed(2)),
        transform: `rotate(${Math.floor(rand(-20, 20))}deg)`,
        animationDelay: `${rand(0, 4.5).toFixed(2)}s`,
        color: gold ? GOLD : WHITE,
        '--sway': '0px',
      },
    })
  }
  for (let i = 0; i < counts.dots; i++) {
    const size = Math.floor(rand(3, 8))
    const duration = rand(6, 13)
    out.push({
      key: `d${i}`,
      kind: 'dot',
      className: 'absolute rounded-full snow-fall',
      style: {
        left: `${rand(1, 99).toFixed(2)}%`,
        top: 0,
        width: `${size}px`,
        height: `${size}px`,
        opacity: Number(rand(0.18, 0.63).toFixed(2)),
        backgroundColor: Math.random() < 0.25 ? GOLD : WHITE,
        animationDuration: `${duration.toFixed(2)}s`,
        animationDelay: `${(-Math.random() * duration).toFixed(2)}s`,
        '--sway': `${Math.floor(rand(-16, 16))}px`,
      },
    })
  }
  return out
}
