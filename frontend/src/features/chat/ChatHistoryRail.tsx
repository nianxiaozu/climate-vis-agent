import { Dropdown, type MenuProps } from 'antd'
import { useCallback, useEffect, useRef, useState, type PointerEvent, type RefObject } from 'react'

import styles from './chat.module.css'
import type { ChatTurn } from './ChatSessionContext'
import { chatTurnId } from './ChatTurn'

const LOAD_OLDER = 'load-older'
const HOVER_CLOSE_DELAY = 200

interface ChatHistoryRailProps {
  turns: ChatTurn[]
  messagesRef: RefObject<HTMLDivElement | null>
  turnListRef: RefObject<HTMLOListElement | null>
  hasOlder: boolean
  loadingOlder: boolean
  onLoadOlder: () => void
}

function revealWithin(container: HTMLElement, item: Element) {
  const viewport = container.getBoundingClientRect()
  const bounds = item.getBoundingClientRect()
  if (bounds.top < viewport.top) {
    container.scrollTop += bounds.top - viewport.top
  } else if (bounds.bottom > viewport.bottom) {
    container.scrollTop += bounds.bottom - viewport.bottom
  }
}

export function ChatHistoryRail({
  turns, messagesRef, turnListRef, hasOlder, loadingOlder, onLoadOlder,
}: ChatHistoryRailProps) {
  const [open, setOpen] = useState(false)
  const [activeId, setActiveId] = useState<string>()
  const [previewId, setPreviewId] = useState<string>()
  const rail = useRef<HTMLButtonElement>(null)
  const closeTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  const pressedPointer = useRef('')
  const highlightedId = previewId ?? activeId ?? chatTurnId(turns[turns.length - 1])

  useEffect(() => {
    const log = messagesRef.current
    const list = turnListRef.current
    if (!log || !list) return

    let frame = 0
    const measure = () => {
      if (log.scrollHeight - log.clientHeight - log.scrollTop <= 2) {
        setActiveId(list.lastElementChild?.id)
        return
      }
      const readingLine = log.getBoundingClientRect().top + 16
      let active = list.firstElementChild
      for (const item of list.children) {
        if (item.getBoundingClientRect().top > readingLine) break
        active = item
      }
      setActiveId(active?.id)
    }
    const scheduleMeasure = () => {
      cancelAnimationFrame(frame)
      frame = requestAnimationFrame(measure)
    }

    log.addEventListener('scroll', scheduleMeasure, { passive: true })
    const observer = new ResizeObserver(scheduleMeasure)
    observer.observe(log)
    observer.observe(list)
    measure()
    return () => {
      log.removeEventListener('scroll', scheduleMeasure)
      observer.disconnect()
      cancelAnimationFrame(frame)
    }
  }, [messagesRef, turnListRef])

  useEffect(() => {
    const button = rail.current
    const marker = button?.querySelector('[data-current]')
    if (button && marker) revealWithin(button, marker)
  }, [activeId, turns.length])

  useEffect(() => () => clearTimeout(closeTimer.current), [])

  const revealHighlighted = useCallback((popup: HTMLDivElement | null) => {
    const menu = popup?.querySelector<HTMLElement>('[role="menu"]')
    const item = menu?.querySelector(`[data-prompt="${highlightedId}"]`)?.closest('[role="menuitem"]')
    if (menu && item) revealWithin(menu, item)
  }, [highlightedId])

  const items: NonNullable<MenuProps['items']> = turns.map((turn) => {
    const key = chatTurnId(turn)
    const prompt = turn.request.message.replace(/\s+/g, ' ').trim()
    return {
      key,
      label: <span className={styles.historyPrompt} title={prompt} data-prompt={key}>{prompt}</span>,
    }
  })
  if (hasOlder) {
    items.unshift(
      { key: LOAD_OLDER, label: loadingOlder ? '正在加载更早提问…' : '加载更早提问', disabled: loadingOlder },
      { type: 'divider' },
    )
  }

  function closeMenu() {
    clearTimeout(closeTimer.current)
    setPreviewId(undefined)
    setOpen(false)
  }

  function previewTurn(event: PointerEvent<HTMLSpanElement>, key: string) {
    if (event.pointerType !== 'mouse') return
    clearTimeout(closeTimer.current)
    setPreviewId(key)
    setOpen(true)
  }

  function leavePreview(event: PointerEvent<HTMLElement>) {
    if (event.pointerType !== 'mouse' || !previewId) return
    clearTimeout(closeTimer.current)
    // Allow the pointer to cross the gap between the markers and the menu.
    closeTimer.current = setTimeout(closeMenu, HOVER_CLOSE_DELAY)
  }

  function navigateHistory(key: string) {
    if (key === LOAD_OLDER) {
      onLoadOlder()
      return
    }
    closeMenu()
    const log = messagesRef.current
    const target = log?.ownerDocument.getElementById(key)
    if (!log || !target || !turnListRef.current?.contains(target)) return

    target.focus({ preventScroll: true })
    log.scrollTop += target.getBoundingClientRect().top - log.getBoundingClientRect().top - 8
    setActiveId(key)
  }

  return (
    <div className={styles.historyRail}>
      <Dropdown
        placement="left"
        trigger={['click']}
        autoFocus={!previewId}
        open={open}
        onOpenChange={(nextOpen, { source }) => {
          if (source !== 'trigger') return
          if (nextOpen) setOpen(true)
          else closeMenu()
        }}
        destroyOnHidden
        popupRender={(menu) => (
          <div ref={revealHighlighted} onPointerEnter={() => clearTimeout(closeTimer.current)}
            onPointerLeave={leavePreview}>
            {menu}
          </div>
        )}
        classNames={{ menu: styles.historyMenu, itemContent: styles.historyItemContent }}
        menu={{ items, selectable: true, selectedKeys: [highlightedId], onClick: ({ key }) => navigateHistory(key) }}
      >
        <button ref={rail} type="button" className={styles.historyTrigger} aria-label="历史提问导航"
          aria-haspopup="menu" aria-expanded={open} onPointerEnter={() => clearTimeout(closeTimer.current)}
          onPointerLeave={leavePreview}>
          {turns.map((turn) => {
            const key = chatTurnId(turn)
            return <span key={key} className={styles.historyMark} aria-hidden="true"
              data-turn={key} data-current={key === activeId ? '' : undefined}
              data-highlighted={key === highlightedId ? '' : undefined}
              onPointerEnter={(event) => previewTurn(event, key)}
              onPointerDown={(event) => { pressedPointer.current = event.pointerType }}
              onClick={(event) => {
                if (pressedPointer.current !== 'mouse' || event.detail === 0) return
                event.stopPropagation()
                navigateHistory(key)
              }} />
          })}
        </button>
      </Dropdown>
    </div>
  )
}
