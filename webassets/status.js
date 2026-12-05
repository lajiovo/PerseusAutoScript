// 复用 status_loader.js 中的统一加载逻辑
async function loadAllStatusData() {
    if (typeof loadUnifiedStatusAndStats === 'function') {
        await loadUnifiedStatusAndStats({
            serviceContainerId: 'dynamicStatusContainer',
            statsContainerId: 'dynamicStatisticsContainer',
            badgeStyleMode: 'status'
        });
    }
}

// 页面加载完成后自动请求一次
document.addEventListener('DOMContentLoaded', () => {
    loadAllStatusData();
    // 定时刷新
    setInterval(loadAllStatusData, 5000);
});
