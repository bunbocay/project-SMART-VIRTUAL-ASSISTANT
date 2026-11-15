const API_URL = '/api/items/';

const CATEGORY_LABELS = {
    SCHOOL_SUPPLIES: 'Đồ dùng học tập',
    CLOTHING: 'Quần áo',
    PACKAGED_FOOD: 'Thực phẩm đóng gói',
    BEVERAGE: 'Thức uống',
    OTHER: 'Khác'
};

const CONDITION_LABELS = {
    GOOD: 'Tốt',
    USABLE: 'Có thể sử dụng',
    NEEDS_REVIEW: 'Cần xem xét',
    UNUSABLE: 'Không thể sử dụng'
};

const CONDITION_CLASSES = {
    GOOD: 'condition-good',
    USABLE: 'condition-usable',
    NEEDS_REVIEW: 'condition-needs-review',
    UNUSABLE: 'condition-unusable'
};

const STATUS_LABELS = {
    AVAILABLE: 'Sẵn sàng',
    BLOCKED: 'Bị khóa'
};

document.addEventListener('DOMContentLoaded', loadItems);

function escapeHtml(value) {
    return String(value ?? '')
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
}

function showAlert(message, type) {
    const box = document.getElementById('alert-box');
    box.innerHTML = '<div class="alert alert-' + type + '">' + escapeHtml(message) + '</div>';
    setTimeout(() => { box.innerHTML = ''; }, 4000);
}

function getErrorMessage(data) {
    if (!data || data.detail === undefined) {
        return 'Có lỗi xảy ra, vui lòng thử lại.';
    }
    if (typeof data.detail === 'string') {
        return data.detail;
    }
    // Lỗi kiểm tra dữ liệu của FastAPI (422) trả về một danh sách
    return data.detail.map(err => err.msg).join('; ');
}

// Danh sách lô đồ đang hiển thị (đã áp dụng bộ lọc), dùng khi sửa
let currentItems = [];

// Ghép các ô tìm kiếm/lọc thành query string cho GET /api/items/
function buildFilterQuery() {
    const params = new URLSearchParams();
    const search = document.getElementById('search-input').value.trim();
    const category = document.getElementById('filter-category').value;
    const condition = document.getElementById('filter-condition').value;
    const status = document.getElementById('filter-status').value;

    if (search) params.append('search', search);
    if (category) params.append('category', category);
    if (condition) params.append('condition', condition);
    if (status) params.append('status', status);

    const query = params.toString();
    return query ? API_URL + '?' + query : API_URL;
}

// GET /api/items/ (có tìm kiếm/lọc) -> { items: [...], total: n }
async function loadItems() {
    try {
        const response = await fetch(buildFilterQuery());
        const data = await response.json();

        if (!response.ok) {
            showAlert(getErrorMessage(data), 'error');
            return;
        }

        currentItems = data.items;
        renderTable(data.items);
        document.getElementById('total-count').innerText = data.total;
    } catch (error) {
        showAlert('Không kết nối được tới máy chủ.', 'error');
    }
}

function renderTable(items) {
    const tbody = document.getElementById('inventory-body');

    if (items.length === 0) {
        tbody.innerHTML = '<tr><td colspan="8" style="text-align: center; color: #757575;">Kho đang trống</td></tr>';
        return;
    }

    tbody.innerHTML = items.map(item => {
        const statusClass = item.status === 'AVAILABLE' ? 'status-available' : 'status-blocked';

        return '<tr>' +
            '<td>' + item.id + '</td>' +
            '<td>' + escapeHtml(item.name) + '</td>' +
            '<td>' + escapeHtml(CATEGORY_LABELS[item.category] || item.category) + '</td>' +
            '<td>' + item.quantity + '</td>' +
            '<td class="' + (CONDITION_CLASSES[item.condition] || '') + '">' + escapeHtml(CONDITION_LABELS[item.condition] || item.condition) + '</td>' +
            '<td><span class="status-badge ' + statusClass + '">' + escapeHtml(STATUS_LABELS[item.status] || item.status) + '</span></td>' +
            '<td>' + escapeHtml(item.expiry_date || '—') + '</td>' +
            '<td class="action-buttons">' +
                '<button class="btn btn-outline" onclick="openEditModal(' + item.id + ')">Sửa</button>' +
                '<button class="btn btn-danger" onclick="deleteItem(' + item.id + ')">Xóa</button>' +
            '</td>' +
            '</tr>';
    }).join('');
}

function openCreateModal() {
    document.getElementById('form-title').innerText = 'Thêm lô đồ';
    document.getElementById('item-form').reset();
    document.getElementById('item-id').value = '';
    document.getElementById('form-error').style.display = 'none';
    document.getElementById('item-modal').style.display = 'flex';
}

// Lấy lô đồ từ danh sách đang hiển thị rồi đổ vào form sửa
async function openEditModal(id) {
    try {
        const item = currentItems.find(i => i.id === id);

        if (!item) {
            showAlert('Không tìm thấy lô đồ đang hoạt động', 'error');
            loadItems();
            return;
        }

        document.getElementById('form-title').innerText = 'Sửa lô đồ #' + item.id;
        document.getElementById('item-id').value = item.id;
        document.getElementById('name').value = item.name;
        document.getElementById('category').value = item.category;
        document.getElementById('quantity').value = item.quantity;
        document.getElementById('condition').value = item.condition;
        document.getElementById('status').value = item.status;
        document.getElementById('expiry_date').value = item.expiry_date || '';
        document.getElementById('form-error').style.display = 'none';
        document.getElementById('item-modal').style.display = 'flex';
    } catch (error) {
        showAlert('Không kết nối được tới máy chủ.', 'error');
    }
}

function closeItemModal() {
    document.getElementById('item-modal').style.display = 'none';
}

function showFormError(message) {
    const errorBox = document.getElementById('form-error');
    errorBox.innerText = message;
    errorBox.style.display = 'flex';
}

async function submitForm(event) {
    event.preventDefault();

    const id = document.getElementById('item-id').value;
    const expiry = document.getElementById('expiry_date').value;

    const body = {
        name: document.getElementById('name').value.trim(),
        category: document.getElementById('category').value,
        quantity: parseInt(document.getElementById('quantity').value, 10),
        condition: document.getElementById('condition').value,
        status: document.getElementById('status').value,
        expiry_date: expiry === '' ? null : expiry
    };

    if (id === '') {
        await createItem(body);
    } else {
        await updateItem(id, body);
    }
}

// POST /api/items/ -> 201
async function createItem(body) {
    try {
        const response = await fetch(API_URL, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body)
        });
        const data = await response.json();

        if (!response.ok) {
            showFormError(getErrorMessage(data));
            return;
        }

        closeItemModal();
        showAlert('Đã thêm lô đồ #' + data.id, 'success');
        loadItems();
    } catch (error) {
        showFormError('Không kết nối được tới máy chủ.');
    }
}

// PATCH /api/items/{id} -> 200
async function updateItem(id, body) {
    try {
        const response = await fetch(API_URL + id, {
            method: 'PATCH',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body)
        });
        const data = await response.json();

        if (!response.ok) {
            showFormError(getErrorMessage(data));
            return;
        }

        closeItemModal();
        showAlert('Đã cập nhật lô đồ #' + data.id, 'success');
        loadItems();
    } catch (error) {
        showFormError('Không kết nối được tới máy chủ.');
    }
}

// DELETE /api/items/{id} -> 204 (xóa mềm)
async function deleteItem(id) {
    if (!confirm('Bạn có chắc muốn xóa lô đồ #' + id + '?')) {
        return;
    }

    try {
        const response = await fetch(API_URL + id, { method: 'DELETE' });

        if (response.status === 204) {
            showAlert('Đã xóa lô đồ #' + id, 'success');
            loadItems();
            return;
        }

        const data = await response.json();
        showAlert(getErrorMessage(data), 'error');
    } catch (error) {
        showAlert('Không kết nối được tới máy chủ.', 'error');
    }
}
