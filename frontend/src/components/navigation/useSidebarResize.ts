import { useRef, useState, type PointerEvent } from 'react'

type ResizeEvent = PointerEvent<HTMLDivElement>

interface ResizeDrag {
  move: (event: ResizeEvent) => void
  finish?: () => void
}

export function useSidebarResize(start: (event: ResizeEvent) => ResizeDrag | undefined) {
  const drag = useRef<(ResizeDrag & { pointerId: number }) | null>(null)
  const [resizing, setResizing] = useState(false)

  function finish(event: ResizeEvent) {
    const active = drag.current
    if (!active || active.pointerId !== event.pointerId) return
    drag.current = null
    setResizing(false)
    active.finish?.()
  }

  return {
    'data-sidebar-resizing': resizing,
    onPointerDown(event: ResizeEvent) {
      if (drag.current || event.button !== 0 || !event.isPrimary) return
      const gesture = start(event)
      if (!gesture) return

      event.preventDefault()
      if (event.currentTarget.tabIndex >= 0) event.currentTarget.focus({ preventScroll: true })
      event.currentTarget.setPointerCapture?.(event.pointerId)
      drag.current = { ...gesture, pointerId: event.pointerId }
      setResizing(true)
    },
    onPointerMove(event: ResizeEvent) {
      const active = drag.current
      if (active?.pointerId === event.pointerId) active.move(event)
    },
    onPointerUp: finish,
    onPointerCancel: finish,
    onLostPointerCapture: finish,
  }
}
