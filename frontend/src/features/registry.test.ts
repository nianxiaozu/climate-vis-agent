import { describe, expect, it } from 'vitest'

import {
  FEATURE_BY_ID,
  FEATURE_REGISTRY,
  TOOLBAR_GROUPS,
  getGroupFeatures,
} from './registry'

describe('Feature Registry', () => {
  it('keeps the toolbar groups in product order', () => {
    expect(TOOLBAR_GROUPS.map((group) => group.label)).toEqual([
      '文件',
      '数据',
      '时序分析',
      '空间分析',
      '高级分析',
      '对比分析',
      'Agent',
    ])
    expect(TOOLBAR_GROUPS.every((group) => group.featureIds.length > 0)).toBe(
      true,
    )
  })

  it('has unique feature ids and consistent group references', () => {
    const ids = FEATURE_REGISTRY.map((feature) => feature.id)
    expect(new Set(ids).size).toBe(ids.length)

    for (const group of TOOLBAR_GROUPS) {
      for (const featureId of group.featureIds) {
        const feature = FEATURE_BY_ID.get(featureId)
        expect(feature, featureId).toBeDefined()
        expect(feature?.group).toBe(group.id)
      }
    }
  })

  it('marks only implemented features active and keeps the rest planned', () => {
    const activeIds = FEATURE_REGISTRY.filter(
      (feature) => feature.status === 'active',
    )
      .map((feature) => feature.id)
      .sort()
    expect(activeIds).toEqual([
      'agent.open',
      'data.field',
      'data.list',
      'data.preprocess',
      'data.series',
      'data.structure',
      'file.delete',
      'file.download',
      'file.upload',
      'spatial.correlation',
      'spatial.eof',
      'spatial.moments',
      'spatial.pattern-correlation',
      'spatial.regression',
      'spatial.trend',
      'timeseries.emd',
      'timeseries.period',
      'timeseries.powerSpectrum',
      'timeseries.summary',
      'timeseries.wavelet',
    ])
    expect(
      FEATURE_REGISTRY.filter((feature) => feature.status !== 'active').every(
        (feature) => feature.status === 'planned',
      ),
    ).toBe(true)
  })

  it('only allows active features to expose routes or actions', () => {
    for (const feature of FEATURE_REGISTRY) {
      if (feature.status === 'active') {
        expect(Boolean(feature.action || feature.route)).toBe(true)
      } else {
        expect(feature.action).toBeUndefined()
        expect(feature.route).toBeUndefined()
      }
    }
  })

  it('returns features for each group in registry order', () => {
    expect(getGroupFeatures('file').map((feature) => feature.id)).toEqual(['file.upload', 'file.download', 'file.delete'])
  })

  it('uses concise toolbar labels for spatial analysis entries', () => {
    const labels = Object.fromEntries(
      getGroupFeatures('spatial').map(({ id, label }) => [id, label]),
    )
    expect(labels).toEqual({
      'spatial.eof': 'EOF 分解',
      'spatial.trend': '趋势检验',
      'spatial.regression': '空间回归',
      'spatial.correlation': '空间相关',
      'spatial.pattern-correlation': '型态相关',
      'spatial.moments': '偏度与峰度',
    })
  })
})
