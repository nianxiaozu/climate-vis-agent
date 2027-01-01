import { ArrowLeftOutlined } from '@ant-design/icons'
import { Alert, Checkbox, Input, Switch } from 'antd'
import { useEffect, useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'

import { getLlmSettings, saveLlmSettings, testLlmConnection } from '../api/client'
import type { LlmSettings } from '../api/types'
import { AppButton } from '../components/common/AppButton'
import { AvatarSettings } from './AvatarSettings'
import styles from './settings.module.css'

function ModelForm({ saved, onSave }: { saved: LlmSettings; onSave: (value: LlmSettings) => void }) {
  const [model, setModel] = useState(saved.model_name)
  const [url, setUrl] = useState(saved.base_url)
  const [key, setKey] = useState('')
  const [clearKey, setClearKey] = useState(false)
  const [summary, setSummary] = useState(saved.reasoning_summary)
  const [pending, setPending] = useState<'save' | 'test' | null>(null)
  const [notice, setNotice] = useState<{ error: boolean; text: string } | null>(null)

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (pending) return
    const button = (event.nativeEvent as SubmitEvent).submitter
    const testing = button?.getAttribute('value') === 'test'
    setPending(testing ? 'test' : 'save')
    setNotice(null)
    const draft = {
      model_name: model.trim(),
      base_url: url.trim(),
      ...(clearKey || key.trim() ? { api_key: clearKey ? '' : key.trim() } : {}),
      reasoning_summary: summary,
    }
    try {
      if (testing) {
        const result = await testLlmConnection(draft)
        setNotice({ error: false, text: result.message })
      } else {
        const result = await saveLlmSettings(draft)
        onSave(result)
        setModel(result.model_name)
        setUrl(result.base_url)
        setKey('')
        setClearKey(false)
        setNotice({ error: false, text: '已保存，下一条 Agent 消息将使用此配置。' })
      }
    } catch (cause) {
      const action = testing ? '连接测试失败' : '保存失败'
      setNotice({ error: true, text: cause instanceof Error ? `${action}：${cause.message}` : action })
    } finally {
      setPending(null)
    }
  }

  return (
    <form onSubmit={submit} onChange={() => setNotice(null)}>
      <fieldset className={styles.fields} disabled={pending !== null}>
        <div className={styles.field}>
          <label htmlFor="llm-model">模型名称</label>
          <Input id="llm-model" value={model} onChange={event => setModel(event.target.value)} required
            placeholder="输入服务商提供的模型 ID" autoComplete="off" />
        </div>
        <div className={styles.field}>
          <label htmlFor="llm-url">接口地址</label>
          <Input id="llm-url" type="url" value={url} onChange={event => setUrl(event.target.value)} required
            placeholder="https://api.openai.com/v1" aria-describedby="url-hint" />
          <small id="url-hint">填写 OpenAI 兼容服务的基础地址。</small>
        </div>
        <div className={styles.field}>
          <label htmlFor="llm-key">API 密钥</label>
          <Input.Password id="llm-key" value={key} onChange={event => setKey(event.target.value)} disabled={clearKey}
            autoComplete="new-password" placeholder={saved.has_api_key ? '已配置，留空保留当前密钥' : '可选，无需认证的服务可留空'} />
          {saved.has_api_key && <Checkbox checked={clearKey} onChange={event => { setClearKey(event.target.checked); setKey('') }}>清除已保存的密钥</Checkbox>}
        </div>
        <div className={styles.summary}>
          <div>
            <label htmlFor="llm-summary">推理摘要</label>
            <small id="summary-hint">模型支持 Responses API 时可启用。</small>
          </div>
          <Switch id="llm-summary" aria-label="推理摘要" aria-describedby="summary-hint"
            checked={summary} onChange={value => { setSummary(value); setNotice(null) }} />
        </div>
        <div className={styles.actions}>
          <AppButton variant="primary" htmlType="submit" value="save" loading={pending === 'save'}>保存配置</AppButton>
          <AppButton htmlType="submit" value="test" loading={pending === 'test'}>测试连接</AppButton>
        </div>
        {pending === 'test' && <span role="status">正在等待模型回复…</span>}
        {notice && <Alert type={notice.error ? 'error' : 'success'} showIcon title={notice.text}
          role={notice.error ? 'alert' : 'status'} />}
      </fieldset>
    </form>
  )
}

export function SettingsPage() {
  const [saved, setSaved] = useState<LlmSettings | null>(null)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    setError('')
    getLlmSettings(controller.signal).then(value => {
      if (!controller.signal.aborted) setSaved(value)
    }).catch(cause => {
      if (!controller.signal.aborted) setError(cause instanceof Error ? cause.message : '无法读取配置。')
    })
    return () => controller.abort()
  }, [attempt])

  return (
    <div className={styles.page}>
      <header className={styles.header}>
        <div className={styles.headerInner}>
          <Link to="/" viewTransition><ArrowLeftOutlined aria-hidden="true" /> 返回主页</Link>
        </div>
      </header>
      <main className={styles.main}>
        <h1>用户设置</h1>
        <div className={styles.sections}>
          <AvatarSettings />
          <section className={styles.card} aria-labelledby="llm-title">
            <h2 id="llm-title">LLM 配置</h2>
            <p>设置当前工作台的 Climate Agent 使用的模型服务。</p>
            {saved ? <ModelForm saved={saved} onSave={setSaved} /> : error ? (
              <Alert type="error" showIcon title={error}
                action={<AppButton onClick={() => setAttempt(value => value + 1)}>重试</AppButton>} />
            ) : <span role="status">正在读取配置…</span>}
          </section>
        </div>
      </main>
    </div>
  )
}
