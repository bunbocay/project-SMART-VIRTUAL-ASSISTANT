
CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY,

    name TEXT NOT NULL
        CHECK (length(trim(name)) BETWEEN 1 AND 100),

    category TEXT NOT NULL
        CHECK (category IN (
            'SCHOOL_SUPPLIES',
            'CLOTHING',
            'PACKAGED_FOOD',
            'BEVERAGE',
            'OTHER'
        )),

    quantity INTEGER NOT NULL
        CHECK (quantity >= 0 AND typeof(quantity) = 'integer'),

    condition TEXT NOT NULL
        CHECK (condition IN (
            'GOOD',
            'USABLE',
            'NEEDS_REVIEW',
            'UNUSABLE'
        )),

    status TEXT NOT NULL
        CHECK (status IN ('AVAILABLE', 'BLOCKED')),

    expiry_date TEXT,

    is_active INTEGER NOT NULL DEFAULT 1
        CHECK (is_active IN (0, 1)),

    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CHECK (
        status <> 'AVAILABLE'
        OR condition IN ('GOOD', 'USABLE')
    ),

    CHECK (
        status <> 'AVAILABLE'
        OR category NOT IN ('PACKAGED_FOOD', 'BEVERAGE')
        OR expiry_date IS NOT NULL
    )
);