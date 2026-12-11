"""Human-readable quantities grouped by canonical type/unit, not mixed totals."""
from collections import defaultdict,Counter
from app.v3.catalog import BY_ID


def describe(snapshot,proposal,unmatched_line_ids=()):
    used,received=Counter(),Counter(); bytype=defaultdict(lambda:{'supply':0,'demand':0,'allocated':0})
    lotmap={x.lot_id:x for x in snapshot.items}
    for x in snapshot.items:bytype[x.item_type_id]['supply']+=x.quantity
    for x in snapshot.requests:bytype[x.item_type_id]['demand']+=x.quantity
    for line in proposal.lines:
        used[line.lot_id]+=line.quantity;received[line.request_line_id]+=line.quantity
        bytype[lotmap[line.lot_id].item_type_id]['allocated']+=line.quantity
    for k,v in bytype.items():
        v['unit']=BY_ID[k]['unit'];v['name']=BY_ID[k]['name'];v['shortage']=v['demand']-v['allocated'];v['utilization']=v['allocated']/v['supply'] if v['supply'] else 0.
    unmatched=set(unmatched_line_ids)
    return {'per_type':dict(sorted(bytype.items())),
        'demand_lines':[dict(request_id=x.request_id,request_line_id=x.request_line_id,item_type_id=x.item_type_id,unit=BY_ID[x.item_type_id]['unit'],requested=x.quantity,allocated=received[x.request_line_id],remaining=x.quantity-received[x.request_line_id],reason='FULFILLED' if received[x.request_line_id]==x.quantity else 'NO_COMPATIBLE_EDGE' if x.request_line_id in unmatched else 'NOT_FULLY_ALLOCATED') for x in sorted(snapshot.requests,key=lambda x:x.request_line_id)],
        'supply_lots':[dict(lot_id=x.lot_id,item_type_id=x.item_type_id,unit=BY_ID[x.item_type_id]['unit'],available=x.quantity,allocated=used[x.lot_id],unallocated=x.quantity-used[x.lot_id]) for x in sorted(snapshot.items,key=lambda x:x.lot_id)]}
