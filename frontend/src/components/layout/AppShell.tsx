import { Alert } from 'antd'
import { useState } from 'react'
import { Outlet, useLocation, useNavigate } from 'react-router-dom'

import type { DatasetItem } from '../../api/types'
import { useChatData } from '../../features/chat/ChatDataContext'
import {
  getGroupFeatures,
  type FeatureAvailabilityMap,
  type FeatureDefinition,
} from '../../features/registry'
import { useDatasetSession } from '../../features/workspace/DatasetSessionContext'
import { DatasetPickerModal } from '../../features/workspace/DatasetPickerModal'
import { DeleteDatasetModal } from '../../features/workspace/DeleteDatasetModal'
import { Toolbar } from '../navigation/Toolbar'
import { AppHeader } from './AppHeader'
import styles from './layout.module.css'

export function AppShell() {
  const location = useLocation()
  const navigate = useNavigate()
  const session = useDatasetSession()
  const chatData = useChatData()
  const inChat = location.pathname === '/chat'
  const [deleteTarget, setDeleteTarget] = useState<DatasetItem | null>(null)
  const hasDataset = session.dataset !== null
  const analysisAvailability = session.isDeleting
    ? { available: false, reason: '正在删除数据集。' }
    : session.phase !== 'idle'
      ? { available: false, reason: '当前操作尚未完成。' }
      : !session.metadata
        ? { available: false, reason: '请先选择数据集。' }
        : { available: true }

  const availabilityByFeature: FeatureAvailabilityMap = {
    'file.upload': session.isDeleting
      ? { available: false, reason: '正在删除数据集。' }
      : { available: true },
    'file.download': !hasDataset
      ? { available: false, reason: '请先选择数据集。' }
      : session.isDownloading
        ? { available: false, reason: '正在下载当前文件。' }
        : session.isDeleting
          ? { available: false, reason: '正在删除数据集。' }
          : { available: true },
    'file.delete': !hasDataset
      ? { available: false, reason: '请先选择数据集。' }
      : session.isDeleting
        ? { available: false, reason: '正在删除数据集。' }
        : session.phase !== 'idle'
          ? { available: false, reason: '当前操作尚未完成。' }
          : session.isDownloading
            ? { available: false, reason: '正在下载当前文件。' }
            : { available: true },
    'data.refresh': !hasDataset
      ? { available: false, reason: '请先选择数据集。' }
      : session.isDeleting
        ? { available: false, reason: '正在删除数据集。' }
        : session.phase !== 'idle'
          ? { available: false, reason: '当前操作尚未完成。' }
          : { available: true },
    'data.list': session.isDeleting
      ? { available: false, reason: '正在删除数据集。' }
      : session.phase !== 'idle'
        ? { available: false, reason: '当前操作尚未完成。' }
        : { available: true },
    'data.series': analysisAvailability,
    'data.field': analysisAvailability,
    'data.preprocess': analysisAvailability,
    'timeseries.summary': analysisAvailability,
    'timeseries.powerSpectrum': analysisAvailability,
    'timeseries.wavelet': analysisAvailability,
    'timeseries.period': analysisAvailability,
    ...Object.fromEntries(getGroupFeatures('spatial')
      .filter(({ status }) => status === 'active')
      .map(({ id }) => [id, analysisAvailability])),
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
      case 'file.delete':
        if (session.dataset) {
          setDeleteTarget(session.dataset)
        }
        break
      case 'data.refresh':
        void session.refreshMetadata()
        break
      case 'data.list':
        session.openDatasetPicker()
        break
      default:
        break
    }
  }

  async function confirmDeleteDataset(): Promise<void> {
    if (!deleteTarget || session.isDeleting) {
      return
    }
    if (await session.deleteDataset(deleteTarget.dataset_id)) {
      chatData.removeDataset(deleteTarget.dataset_id)
    }
    setDeleteTarget(null)
  }

  return (
    <div className={styles.appShell}>
      <AppHeader>
        <Toolbar
          currentRoute={location.pathname + location.search}
          availabilityByFeature={availabilityByFeature}
          onFeatureSelect={handleFeatureSelect}
        />
      </AppHeader>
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
      <DatasetPickerModal
        open={session.isDatasetPickerOpen}
        datasets={session.datasets}
        currentDatasetId={inChat ? chatData.activeId : session.dataset?.dataset_id ?? null}
        includedDatasetIds={inChat ? new Set(chatData.entries.map(({ dataset }) => dataset.dataset_id)) : undefined}
        loading={session.isDatasetListLoading}
        onClose={session.closeDatasetPicker}
        onSelect={(item) => {
          session.closeDatasetPicker()
          if (inChat) {
            chatData.addDataset(item)
          } else {
            navigate('/workspace?view=data')
            void session.selectDataset(item)
          }
        }}
      />
      <DeleteDatasetModal
        dataset={deleteTarget}
        deleting={session.isDeleting}
        onConfirm={confirmDeleteDataset}
        onCancel={() => {
          if (!session.isDeleting) {
            setDeleteTarget(null)
          }
        }}
      />
    </div>
  )
}
