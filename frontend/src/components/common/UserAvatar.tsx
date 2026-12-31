import { useState, type ImgHTMLAttributes } from 'react'
import { userAvatarUrl } from '../../api/client'

type AvatarProps = Pick<ImgHTMLAttributes<HTMLImageElement>, 'alt' | 'className' | 'height' | 'width'> & {
  revision?: number
}

export function UserAvatar({ revision = 0, alt = '', ...props }: AvatarProps) {
  const [failedRevision, setFailedRevision] = useState<number | null>(null)
  const src = revision ? `${userAvatarUrl}?v=${revision}` : userAvatarUrl
  return <img {...props} src={failedRevision === revision ? '/user-icon.svg' : src} alt={alt}
    onError={() => setFailedRevision(revision)} />
}
