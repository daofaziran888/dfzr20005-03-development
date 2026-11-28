<template>
  <section class="page">
    <header class="page-head">
      <div>
        <h2>运营概览</h2>
        <p class="page-desc">汇总各业务模块的关键指标，先看总量再看异常。</p>
      </div>
    </header>
    <div class="stat-row">
      <article v-for="card in cards" :key="card.label" class="stat-card">
        <span class="stat-label">{{ card.label }}</span>
        <strong class="stat-value">{{ card.value }}</strong>
      </article>
    </div>
    <table class="data-table">
      <thead>
        <tr><th>业务模块</th><th>今日新增</th><th>待处理</th><th>异常量</th></tr>
      </thead>
      <tbody>
        <tr v-for="row in moduleRows" :key="row.name">
          <td>{{ row.name }}</td>
          <td>{{ row.created }}</td>
          <td>{{ row.pending }}</td>
          <td>{{ row.abnormal }}</td>
        </tr>
      </tbody>
    </table>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import { fetchJson } from '@/api/client'

type Overview = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}

const cards = ref<Overview['cards']>([])
const moduleRows = ref<Overview['modules']>([])

onMounted(async () => {
  try {
    const payload = await fetchJson<Overview>('/api/overview')
    cards.value = payload.cards
    moduleRows.value = payload.modules
  } catch {
    cards.value = [{"label": "业务模块", "value": 0}, {"label": "今日新增", "value": 0}]
    moduleRows.value = [{"name": "蜂场选址", "created": 0, "pending": 0, "abnormal": 0}, {"name": "蜂群管理", "created": 0, "pending": 0, "abnormal": 0}, {"name": "转场调度", "created": 0, "pending": 0, "abnormal": 0}, {"name": "花期监测", "created": 0, "pending": 0, "abnormal": 0}, {"name": "病害防治", "created": 0, "pending": 0, "abnormal": 0}, {"name": "蜂蜜采收", "created": 0, "pending": 0, "abnormal": 0}, {"name": "过滤工段", "created": 0, "pending": 0, "abnormal": 0}, {"name": "浓缩工序", "created": 0, "pending": 0, "abnormal": 0}, {"name": "蜂蜜调配", "created": 0, "pending": 0, "abnormal": 0}, {"name": "灌装产线", "created": 0, "pending": 0, "abnormal": 0}, {"name": "标签审核", "created": 0, "pending": 0, "abnormal": 0}, {"name": "质量检测", "created": 0, "pending": 0, "abnormal": 0}, {"name": "成品仓储", "created": 0, "pending": 0, "abnormal": 0}, {"name": "溯源批次", "created": 0, "pending": 0, "abnormal": 0}, {"name": "溯源更正申请", "created": 0, "pending": 0, "abnormal": 0}, {"name": "有机认证", "created": 0, "pending": 0, "abnormal": 0}, {"name": "发运交付", "created": 0, "pending": 0, "abnormal": 0}, {"name": "客诉反馈", "created": 0, "pending": 0, "abnormal": 0}, {"name": "客诉查证待办", "created": 0, "pending": 0, "abnormal": 0}, {"name": "设备维护", "created": 0, "pending": 0, "abnormal": 0}]
  }
})
</script>
