import { useEffect, useRef } from 'react'

import styles from './home.module.css'

const EMIT_INTERVAL_MS = 24
const PARTICLE_DURATION_MS = 520

export function HomePointerTrail() {
  const trailRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const trail = trailRef.current
    if (!trail || typeof Element.prototype.animate !== 'function') return

    const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)')
    const animations = new Set<Animation>()
    let lastEmission = -Infinity

    function clearParticles() {
      for (const animation of animations) animation.cancel()
      animations.clear()
      trail?.replaceChildren()
    }

    function emitParticle(event: PointerEvent) {
      if (!trail || event.pointerType !== 'mouse' || reducedMotion.matches) return
      if (event.timeStamp - lastEmission < EMIT_INTERVAL_MS) return
      lastEmission = event.timeStamp

      const dot = document.createElement('span')
      const spread = (Math.random() - 0.5) * 28
      const rise = 14 + Math.random() * 18
      dot.style.left = `${event.clientX + spread / 3}px`
      dot.style.top = `${event.clientY}px`
      trail.append(dot)

      const animation = dot.animate([
        { transform: 'translate(-50%, -50%) scale(0.95)', opacity: 0.85 },
        { transform: `translate(${spread}px, -${rise}px) scale(0.2)`, opacity: 0 },
      ], { duration: PARTICLE_DURATION_MS, easing: 'ease-out' })
      animations.add(animation)
      animation.onfinish = () => {
        animations.delete(animation)
        dot.remove()
      }
    }

    window.addEventListener('pointermove', emitParticle, { passive: true })
    reducedMotion.addEventListener('change', clearParticles)
    return () => {
      window.removeEventListener('pointermove', emitParticle)
      reducedMotion.removeEventListener('change', clearParticles)
      clearParticles()
    }
  }, [])

  return <div ref={trailRef} className={styles.pointerTrail} aria-hidden="true" />
}
