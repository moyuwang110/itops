<template>
  <div class="page-container">
    <h2 class="page-title">告警列表</h2>

    <AlertTable status="problem" show-noise show-acknowledge
               empty-text="暂无未恢复问题（Zabbix 当前无 active problem）" />
  </div>
</template>

<script setup>
import AlertTable from '../../components/AlertTable.vue'
</script>
