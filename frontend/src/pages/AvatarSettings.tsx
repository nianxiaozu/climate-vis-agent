import { UploadOutlined } from '@ant-design/icons'
import { useRef, useState, type ChangeEvent } from 'react'

import { uploadUserAvatar } from '../api/client'
import { AppButton } from '../components/common/AppButton'
import { UserAvatar } from '../components/common/UserAvatar'
import styles from './settings.module.css'

export function AvatarSettings() {
  const picker = useRef<HTMLInputElement>(null)
  const [revision, setRevision] = useState(0)
  const [uploading, setUploading] = useState(false)
  const [error, setError] = useState('')

  async function chooseFile(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0]
    event.target.value = ''
    if (!file || uploading) return
    setError('')
    if (file.size > 5 * 1024 * 1024) {
      setError('头像文件不能超过 5 MB。')
      return
    }
    setUploading(true)
    try {
      await uploadUserAvatar(file)
      setRevision(Date.now())
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : '头像上传失败，请重试。')
    } finally {
      setUploading(false)
    }
  }

  return (
    <section className={styles.card} aria-labelledby="avatar-title">
      <h2 id="avatar-title">用户头像</h2>
      <div className={styles.avatarRow}>
        <UserAvatar revision={revision} width={64} height={64} alt="当前头像" className={styles.avatarPreview} />
        <div>
          <input ref={picker} type="file" accept="image/png,image/jpeg,image/webp"
            aria-label="选择头像图片" hidden onChange={chooseFile} />
          <AppButton icon={<UploadOutlined />} loading={uploading} onClick={() => picker.current?.click()}>上传头像</AppButton>
          <small>PNG、JPEG 或 WebP，最大 5 MB。图片将居中裁为正方形。</small>
        </div>
      </div>
      {error ? <div role="alert" className={styles.avatarError}>{error}</div>
        : revision > 0 && !uploading && <div role="status" className={styles.avatarSuccess}>头像已更新。</div>}
    </section>
  )
}
