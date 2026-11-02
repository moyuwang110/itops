<template>
  <div class="page-container">
    <h2 class="page-title">已恢复告警</h2>

    <AlertTable status="resolved" show-recovered-at empty-text="暂无已恢复告警" />
  </div>
</template>

<script setup>
import AlertTable from '../../components/AlertTable.vue'
</script>
