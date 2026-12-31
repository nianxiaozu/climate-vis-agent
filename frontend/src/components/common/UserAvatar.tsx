import {
  createContext, useContext, useEffect, useRef, useState,
  type ImgHTMLAttributes, type ReactNode,
} from 'react'
import { userAvatarUrl } from '../../api/client'
import styles from './user-avatar.module.css'

const AvatarContext = createContext({ revision: 0, refresh: () => {} })

export function presetAvatarUrl(preset: number) {
  return `${import.meta.env.BASE_URL}user-icon${preset}.svg`
}

export function UserAvatarProvider({ children }: { children: ReactNode }) {
  const [revision, setRevision] = useState(0)
  const channel = useRef<BroadcastChannel | null>(null)

  useEffect(() => {
    if (typeof BroadcastChannel === 'undefined') return
    const updates = new BroadcastChannel('climate-user-avatar')
    updates.onmessage = () => setRevision(value => value + 1)
    channel.current = updates
    return () => {
      channel.current = null
      updates.close()
    }
  }, [])

  function refresh() {
    setRevision(value => value + 1)
    channel.current?.postMessage('changed')
  }

  return <AvatarContext.Provider value={{ revision, refresh }}>{children}</AvatarContext.Provider>
}

export function useUserAvatar() {
  return useContext(AvatarContext)
}

export function AvatarCircle({ children, className = '' }: { children: ReactNode; className?: string }) {
  return <span className={`${styles.circle} ${className}`}>{children}</span>
}

type AvatarProps = Pick<ImgHTMLAttributes<HTMLImageElement>, 'alt' | 'className' | 'height' | 'width'>

export function UserAvatar({ alt = '', ...props }: AvatarProps) {
  const { revision } = useUserAvatar()
  const [failedRevision, setFailedRevision] = useState<number | null>(null)
  const src = revision ? `${userAvatarUrl}?v=${revision}` : userAvatarUrl
  return <img {...props} src={failedRevision === revision ? presetAvatarUrl(1) : src} alt={alt}
    onError={() => setFailedRevision(revision)} />
}
