import { Alert } from 'antd'
import { Outlet, useLocation, useNavigate } from 'react-router-dom'

import {
  type FeatureAvailabilityMap,
  type FeatureDefinition,
} from '../../features/registry'
import { useDatasetSession } from '../../features/workspace/DatasetSessionContext'
import { Toolbar } from '../navigation/Toolbar'
import { AppHeader } from './AppHeader'
import styles from './layout.module.css'

export function AppShell() {
  const location = useLocation()
  const navigate = useNavigate()
  const session = useDatasetSession()

  const availabilityByFeature: FeatureAvailabilityMap = {
    'file.upload': { available: true },
    'file.download': session.dataset
      ? {
          available: !session.isDownloading,
          reason: session.isDownloading ? '正在下载当前文件。' : undefined,
        }
      : { available: false, reason: '请先上传数据集。' },
    'data.refresh': session.dataset
      ? {
          available: session.phase === 'idle',
          reason:
            session.phase === 'idle' ? undefined : '当前操作尚未完成。',
        }
      : { available: false, reason: '请先上传数据集。' },
    'data.list': session.isDatasetListLoading
      ? { available: false, reason: '正在读取数据集目录。' }
      : { available: true },
    'agent.open': { available: true },
  }

  function handleFeatureSelect(feature: FeatureDefinition): void {
    if (feature.status !== 'active') {
      return
    }
    const availability = availabilityByFeature[feature.id]
    if (availability && !availability.available) {
      return
    }

    if (feature.route) {
      navigate(feature.route)
      return
    }

    switch (feature.action) {
      case 'file.upload':
        session.openFilePicker()
        break
      case 'file.download':
        void session.downloadDataset()
        break
      case 'data.refresh':
        void session.refreshMetadata()
        break
      case 'data.list':
        void session.refreshDatasetList()
        break
      default:
        break
    }
  }

  return (
    <div className={styles.appShell}>
      <AppHeader />
      <Toolbar
        currentPath={location.pathname}
        availabilityByFeature={availabilityByFeature}
        onFeatureSelect={handleFeatureSelect}
      />
      {session.error ? (
        <div className={styles.alertBar}>
          <Alert
            type="error"
            showIcon
            closable
            title={session.error.message}
            description={
              <span>
                错误码：<code>{session.error.code}</code>
              </span>
            }
            onClose={session.dismissError}
          />
        </div>
      ) : null}
      <div className={styles.routeArea}>
        <Outlet />
      </div>
    </div>
  )
}
