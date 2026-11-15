function showNotice(actionName) {
    document.getElementById('modal-title').innerText = actionName;
    document.getElementById('modal-body').innerText = 'Tính năng "' + actionName + '" đang được kết nối với Backend Python FastAPI.';
    document.getElementById('modal').style.display = 'flex';
}

function closeModal() {
    document.getElementById('modal').style.display = 'none';
}
