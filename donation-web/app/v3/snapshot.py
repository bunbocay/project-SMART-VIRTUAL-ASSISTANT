"""Read consistent supply and demand on one transaction, never mutate stock."""
import json
from datetime import datetime,timezone
from app.v3.database import get_db
from app.v3.contracts import Snapshot,Supply,Demand

def read_snapshot():
    with get_db() as c:
        as_of=datetime.now(timezone.utc).isoformat()
        lots=c.execute('SELECT * FROM v_inventory_quantities WHERE available_quantity>0 ORDER BY id').fetchall()
        demands=c.execute('SELECT * FROM v_request_quantities WHERE remaining_quantity>0 ORDER BY approved_at,request_id,line_order,id').fetchall()
        # Fail closed if negative balance in an active row, not silently clamp to zero.
        if c.execute('SELECT 1 FROM v_inventory_quantities WHERE available_quantity<0 UNION ALL SELECT 1 FROM v_request_quantities WHERE remaining_quantity<0 LIMIT 1').fetchone(): raise RuntimeError('Negative balance: reconcile before allocation')
        return Snapshot(as_of=as_of,items=[Supply(lot_id=x['id'],item_type_id=x['item_type_id'],subtype=x['subtype'],attributes=json.loads(x['attributes_json']),condition=x['condition'],expiry_date=x['expiry_date'],quantity=x['available_quantity']) for x in lots],requests=[Demand(request_id=x['request_id'],request_line_id=x['id'],line_order=x['line_order'],approved_at=x['approved_at'],item_type_id=x['item_type_id'],subtype=x['subtype'],requirements=json.loads(x['requirements_json']),min_condition=x['min_condition'],quantity=x['remaining_quantity']) for x in demands])
