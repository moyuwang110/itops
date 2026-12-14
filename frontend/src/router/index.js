import { createRouter, createWebHashHistory } from 'vue-router'
import { useAuthStore } from '../stores/auth'

const routes = [
  { path: '/login', name: 'login', component: () => import('../views/LoginView.vue'), meta: { public: true } },
  // 监控大屏：全屏独立路由，不使用主布局（无侧边栏）
  { path: '/screen', name: 'screen', component: () => import('../views/ScreenView.vue'), meta: { title: '监控大屏' } },
  {
    path: '/',
    component: () => import('../layouts/MainLayout.vue'),
    redirect: '/dashboard',
    children: [
      { path: 'dashboard', name: 'dashboard', component: () => import('../views/DashboardView.vue'), meta: { title: '总览仪表盘', icon: 'Odometer' } },
      { path: 'workbench', name: 'workbench', component: () => import('../views/WorkbenchView.vue'), meta: { title: '告警工作台', icon: 'Platform' } },
      {
        path: 'alerts',
        name: 'alerts',
        component: () => import('../views/alerts/AlertListView.vue'),
        meta: { title: '告警列表', group: '告警中心', icon: 'Bell' },
      },
      {
        path: 'alerts/resolved',
        name: 'alerts-resolved',
        component: () => import('../views/alerts/ResolvedAlertsView.vue'),
        meta: { title: '已恢复告警', group: '告警中心', icon: 'CircleCheck' },
      },
      {
        path: 'alerts/:id',
        name: 'alert-detail',
        component: () => import('../views/alerts/AlertDetailView.vue'),
        meta: { title: '告警分析工作台', group: '告警中心', icon: 'Bell', hidden: true },
      },
      {
        path: 'reports',
        name: 'reports',
        component: () => import('../views/reports/ReportListView.vue'),
        meta: { title: 'AI 分析报告', group: '工作台', icon: 'Document' },
      },
      {
        path: 'reports/:id',
        name: 'report-detail',
        component: () => import('../views/reports/ReportDetailView.vue'),
        meta: { title: '报告详情', group: '工作台', icon: 'Document', hidden: true },
      },
      { path: 'monitoring', name: 'monitoring', component: () => import('../views/monitoring/MonitoringView.vue'), meta: { title: '监控项查询', icon: 'Monitor' } },
      { path: 'monitoring/runtime', redirect: '/report-output/runtime' },
      { path: 'monitoring/hosts', name: 'monitoring-hosts', component: () => import('../views/monitoring/HostsView.vue'), meta: { title: 'Zabbix 主机', icon: 'Monitor' } },
      { path: 'monitoring/problems', name: 'monitoring-problems', component: () => import('../views/monitoring/ProblemsView.vue'), meta: { title: '未恢复问题', icon: 'Warning' } },
      { path: 'vms', name: 'vms', component: () => import('../views/virtualization/VMsView.vue'), meta: { title: 'Vcenter', icon: 'Cpu' } },
      { path: 'assets', name: 'assets', component: () => import('../views/assets/AssetListView.vue'), meta: { title: '资产中心', icon: 'Coin' } },
      { path: 'assets/types', name: 'assets-types', component: () => import('../views/assets/AssetTypeView.vue'), meta: { title: '类型与属性', icon: 'Grid' } },
      { path: 'assets/topology', name: 'assets-topology', component: () => import('../views/assets/AssetTopologyView.vue'), meta: { title: '关系拓扑', icon: 'Share' } },
      { path: 'assets/changes', name: 'assets-changes', component: () => import('../views/assets/AssetChangeView.vue'), meta: { title: '变更记录', icon: 'Tickets' } },
      { path: 'cmdb', redirect: '/assets' },
      { path: 'logs', name: 'logs', component: () => import('../views/logs/LogQueryView.vue'), meta: { title: '日志查询', icon: 'Tickets' } },
      { path: 'report-output', name: 'report-output', component: () => import('../views/ReportOutputView.vue'), meta: { title: '报表输出', icon: 'Printer' } },
      { path: 'report-output/runtime', name: 'report-runtime', component: () => import('../views/monitoring/RuntimeView.vue'), meta: { title: '服务器运行分析', icon: 'TrendCharts' } },
      { path: 'ipam', name: 'ipam', component: () => import('../views/ipam/IPAMView.vue'), meta: { title: 'IPAM 管理', icon: 'Connection' } },
      { path: 'toolbox', redirect: '/ipam' },
      { path: 'toolbox/scan', redirect: '/ipam' },
      { path: 'toolbox/dhcp', name: 'toolbox-dhcp', component: () => import('../views/toolbox/DhcpInfoView.vue'), meta: { title: 'DHCP 信息', icon: 'Promotion' } },
      { path: 'agents', name: 'agents', component: () => import('../views/settings/AgentsView.vue'), meta: { title: 'AI 分析 Agent', icon: 'MagicStick' } },
      {
        path: 'settings/:tab?',
        name: 'settings',
        component: () => import('../views/settings/SettingsView.vue'),
        meta: {
          title: '系统配置', icon: 'Setting',
          children: [
            { path: 'zabbix', title: 'Zabbix' },
            { path: 'llm', title: '大模型' },
            { path: 'logs', title: '日志平台' },
            { path: 'vmware', title: 'VMware vCenter' },
            { path: 'notify', title: '通知渠道' },
            { path: 'system', title: '分析参数' },
          ],
        },
      },
    ],
  },
  { path: '/:pathMatch(.*)*', redirect: '/dashboard' },
]

const router = createRouter({
  history: createWebHashHistory(),
  routes,
})

router.beforeEach((to) => {
  const auth = useAuthStore()
  // token 由 httpOnly Cookie 管理，前端用 username 作为已登录的快速判断
  // （真正的鉴权由后端 Cookie 校验，401 时响应拦截器会跳转登录）
  if (!to.meta.public && !auth.username) {
    return { name: 'login', query: { redirect: to.fullPath } }
  }
  if (to.name === 'login' && auth.username) {
    return { name: 'dashboard' }
  }
  return true
})

export default router
