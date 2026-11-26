"""Read V3 balances in one read transaction; never mutate stock."""
import json
from datetime import datetime,timezone
from app.v3.database import get_db
from app.v3.contracts import Snapshot,Supply,Demand


def snapshot_from_connection(c):
    as_of=datetime.now(timezone.utc).isoformat()
    # Check raw balances too: the views can mask a negative balance on inactive rows.
    if c.execute('''SELECT 1 FROM v_inventory_quantities WHERE approved_quantity-withdrawn_quantity-reserved_quantity-delivered_quantity<0
        UNION ALL SELECT 1 FROM v_request_quantities WHERE approved_quantity-cancelled_quantity-reserved_quantity-received_quantity<0 LIMIT 1''').fetchone():
        raise RuntimeError('Negative balance: reconcile before allocation')
    lots=c.execute('SELECT * FROM v_inventory_quantities WHERE available_quantity>0 ORDER BY id').fetchall()
    demands=c.execute('SELECT * FROM v_request_quantities WHERE remaining_quantity>0 ORDER BY approved_at,request_id,line_order,id').fetchall()
    return Snapshot(as_of=as_of,items=[Supply(lot_id=x['id'],item_type_id=x['item_type_id'],subtype=x['subtype'],attributes=json.loads(x['attributes_json']),condition=x['condition'],expiry_date=x['expiry_date'],quantity=x['available_quantity']) for x in lots],requests=[Demand(request_id=x['request_id'],request_line_id=x['id'],line_order=x['line_order'],approved_at=x['approved_at'],item_type_id=x['item_type_id'],subtype=x['subtype'],requirements=json.loads(x['requirements_json']),min_condition=x['min_condition'],quantity=x['remaining_quantity']) for x in demands])


def read_snapshot():
    with get_db() as c: return snapshot_from_connection(c)
