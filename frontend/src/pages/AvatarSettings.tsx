import { CheckOutlined, UploadOutlined } from '@ant-design/icons'
import { useEffect, useRef, useState, type ChangeEvent } from 'react'

import { getUserAvatarSelection, resetUserAvatar, selectUserAvatar, uploadUserAvatar } from '../api/client'
import { AppButton } from '../components/common/AppButton'
import { AvatarCircle, presetAvatarUrl, UserAvatar, useUserAvatar } from '../components/common/UserAvatar'
import styles from './settings.module.css'

const AVATAR_PRESETS = [1, 2, 3, 4, 5, 6, 7]
const DEFAULT_PRESET = 1
const MAX_DIMENSION = 1024
const SVG_TYPE = 'image/svg+xml'
const INVALID_IMAGE = '无法读取图片，请上传有效的 PNG、JPEG、WebP 或 SVG 图片。'
type AvatarOperation = 'upload' | 'preset' | 'reset'

function validateAvatarDimensions(width: number, height: number) {
  if (!width || !height) throw new Error(INVALID_IMAGE)
  if (Math.max(width, height) > MAX_DIMENSION) throw new Error('图片宽度和高度均不能超过 1024 像素。')
}

async function rasterizeSvgAvatar(file: File): Promise<Blob> {
  const url = URL.createObjectURL(file.slice(0, file.size, SVG_TYPE))
  try {
    const image = new Image()
    image.src = url
    await image.decode().catch(() => { throw new Error(INVALID_IMAGE) })
    const { naturalWidth: width, naturalHeight: height } = image
    validateAvatarDimensions(width, height)

    const canvas = document.createElement('canvas')
    canvas.width = width
    canvas.height = height
    const context = canvas.getContext('2d')
    if (!context) throw new Error('无法转换 SVG 头像。')
    context.drawImage(image, 0, 0, width, height)
    return await new Promise<Blob>((resolve, reject) => {
      canvas.toBlob(blob => {
        if (blob) resolve(blob)
        else reject(new Error('无法转换 SVG 头像。'))
      }, 'image/png')
    })
  } finally {
    URL.revokeObjectURL(url)
  }
}

async function prepareAvatarFile(file: File): Promise<Blob> {
  if (file.size > 5 * 1024 * 1024) throw new Error('头像文件不能超过 5 MB。')
  if (file.type === SVG_TYPE || /\.svg$/i.test(file.name)) return rasterizeSvgAvatar(file)
  if (typeof createImageBitmap === 'undefined') return file

  const bitmap = await createImageBitmap(file).catch(() => {
    throw new Error(INVALID_IMAGE)
  })
  try {
    validateAvatarDimensions(bitmap.width, bitmap.height)
    return file
  } finally {
    bitmap.close()
  }
}

export function AvatarSettings() {
  const picker = useRef<HTMLInputElement>(null)
  const selectionRead = useRef<AbortController | null>(null)
  const { revision, refresh } = useUserAvatar()
  const [selectedPreset, setSelectedPreset] = useState<number | null>(null)
  const [pending, setPending] = useState<AvatarOperation | null>(null)
  const [notice, setNotice] = useState<{ error: boolean; text: string } | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    selectionRead.current = controller
    getUserAvatarSelection(controller.signal).then(({ preset }) => {
      if (!controller.signal.aborted) setSelectedPreset(preset)
    }).catch(() => {
      // Keep the last confirmed selection if the read fails.
    })
    return () => controller.abort()
  }, [revision])

  async function updateAvatar(operation: AvatarOperation, preset: number | null, save: () => Promise<void>) {
    if (pending) return
    setPending(operation)
    setNotice(null)
    try {
      await save()
      selectionRead.current?.abort()
      setSelectedPreset(preset)
      refresh()
      setNotice({ error: false, text: operation === 'reset' ? '已恢复默认头像。' : '头像已更新。' })
    } catch (cause) {
      setNotice({ error: true, text: cause instanceof Error ? cause.message : '头像更新失败，请重试。' })
    } finally {
      setPending(null)
    }
  }

  function chooseFile(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0]
    event.target.value = ''
    if (file) void updateAvatar('upload', null, async () => {
      await uploadUserAvatar(await prepareAvatarFile(file))
    })
  }

  return (
    <section className={styles.card} aria-labelledby="avatar-title">
      <h2 id="avatar-title">用户头像</h2>
      <div className={styles.avatarRow}>
        <AvatarCircle className={styles.avatarPreview}>
          <UserAvatar width={62} height={62} alt="当前头像" />
        </AvatarCircle>
        <div>
          <input ref={picker} type="file" accept={`image/png,image/jpeg,image/webp,${SVG_TYPE},.svg`}
            aria-label="选择头像图片" hidden disabled={pending !== null} onChange={chooseFile} />
          <div className={styles.avatarActions}>
            <AppButton icon={<UploadOutlined />} loading={pending === 'upload'} disabled={pending !== null}
              onClick={() => picker.current?.click()}>上传头像</AppButton>
            <AppButton loading={pending === 'reset'} disabled={pending !== null}
              onClick={() => void updateAvatar('reset', DEFAULT_PRESET, resetUserAvatar)}>恢复默认头像</AppButton>
          </div>
          <small>PNG、JPEG、WebP 或 SVG，最大 5 MB，宽高各不超过 1024 像素。图片将居中裁为正方形。</small>
        </div>
      </div>
      <div className={styles.avatarPresets} role="group" aria-label="预设头像">
        {AVATAR_PRESETS.map(preset => (
          <button key={preset} className={styles.avatarPreset} type="button"
            aria-label={preset === 1 ? '预设头像 1（默认）' : `预设头像 ${preset}`}
            aria-pressed={selectedPreset === preset} disabled={pending !== null}
            onClick={() => void updateAvatar('preset', preset, () => selectUserAvatar(preset))}>
            <AvatarCircle><img src={presetAvatarUrl(preset)} width={48} height={48} alt="" /></AvatarCircle>
            {selectedPreset === preset && <span className={styles.avatarCheck} aria-hidden="true"><CheckOutlined /></span>}
          </button>
        ))}
      </div>
      {notice && <div role={notice.error ? 'alert' : 'status'} className={notice.error ? styles.avatarError : styles.avatarSuccess}>
        {notice.text}
      </div>}
    </section>
  )
}
