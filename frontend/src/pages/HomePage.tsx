import { ArrowRightOutlined, LineChartOutlined, MessageOutlined } from '@ant-design/icons'
import { Link } from 'react-router-dom'

import { AvatarCircle, UserAvatar } from '../components/common/UserAvatar'
import { ApiStatusBadge } from '../components/layout/ApiStatusBadge'
import { HomePointerTrail } from './HomePointerTrail'
import styles from './home.module.css'

export function HomePage() {
  return (
    <div className={styles.home}>
      <div className={styles.backdrop} aria-hidden="true">
        <img src="/home-glacier.jpg" alt="" width={1672} height={941} fetchPriority="high" />
      </div>
      <HomePointerTrail />
      <header className={styles.header}>
        <div className={styles.headerInner}>
          <div className={styles.brand}>
            <img src="/favicon.svg" width={28} height={28} alt="" />
            <span>Cliemt Vis Agent</span>
          </div>
          <div className={styles.headerActions}>
            <ApiStatusBadge />
            <Link to="/settings" className={styles.avatar} aria-label="用户设置" title="用户设置" viewTransition>
              <AvatarCircle><UserAvatar width={34} height={34} /></AvatarCircle>
            </Link>
          </div>
        </div>
      </header>

      <main className={styles.main}>
        <section className={styles.hero} aria-labelledby="home-title">
          <h1 id="home-title">古气候数据 <span>分析与可视化</span></h1>
          <p>面向 NetCDF 气候数据的交互式研究平台。</p>
        </section>

        <nav className={styles.destinations} aria-label="选择分析方式">
          <Link className={styles.destination} to="/workspace" viewTransition aria-labelledby="home-workspace-title" aria-describedby="home-workspace-description">
            <span className={styles.destinationIcon}><LineChartOutlined aria-hidden="true" /></span>
            <div className={styles.destinationCopy}>
              <h2 id="home-workspace-title">数据工作台</h2>
              <p id="home-workspace-description">导入数据集，查看变量、时间序列和空间场。</p>
            </div>
            <ArrowRightOutlined className={styles.destinationArrow} aria-hidden="true" />
          </Link>
          <Link className={`${styles.destination} ${styles.destinationSecondary}`} to="/chat" viewTransition aria-labelledby="home-agent-title" aria-describedby="home-agent-description">
            <span className={`${styles.destinationIcon} ${styles.agentIcon}`}><MessageOutlined aria-hidden="true" /></span>
            <div className={styles.destinationCopy}>
              <h2 id="home-agent-title">Climate Agent</h2>
              <p id="home-agent-description">用自然语言发起分析，查看计算过程和生成的图表。</p>
            </div>
            <ArrowRightOutlined className={styles.destinationArrow} aria-hidden="true" />
          </Link>
        </nav>
      </main>
    </div>
  )
}
