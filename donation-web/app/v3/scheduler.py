"""Optional separate worker. Never starts in ASGI lifespan or with draft policy.
python -m app.v3.scheduler --once (checks current VN minute); --watch for worker.
"""
import argparse,logging,time
from datetime import datetime,timezone
from app.v3.database import get_db
from app.v3.compatibility import VN,MatchingInputError
from app.v3.contracts import RunIn
from app.v3.allocation_engine import AllocationError,validate_config
from app.v3.allocation_service import setting,context_from_connection,create_run,RunConflict,PolicyNotActive,_live_inputs

def tick(now=None,*,phase2_policy_loader=None):
    now=now or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None: raise ValueError('Timezone-aware now required')
    with get_db() as c:
        try:
            if phase2_policy_loader is None and c.execute('PRAGMA user_version').fetchone()[0]==3:
                context_from_connection(c)
            else:
                _live_inputs(c,phase2_policy_loader)
        except PolicyNotActive: return None
        if now.astimezone(VN).strftime('%H:%M')!=setting(c,'schedule_local'): return None
        algo=setting(c,'scheduled_algorithm')
        if algo not in ('A','B','C'): return None
        cfg=validate_config(RunIn(algorithm=algo,alpha=setting(c,'g5_scheduled_alpha') if algo=='C' else None))
    kwargs={} if phase2_policy_loader is None else {'phase2_policy_loader':phase2_policy_loader}
    return create_run(cfg,actor_id=None,triggered_by='SCHEDULED',now=now,**kwargs)

def main():
    p=argparse.ArgumentParser(); g=p.add_mutually_exclusive_group(required=True);g.add_argument('--once',action='store_true');g.add_argument('--watch',action='store_true');args=p.parse_args()
    logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s')
    while True:
        try:
            from app.v3.phase2.runtime import runtime_loader
            run=tick(phase2_policy_loader=runtime_loader())
            if run: logging.info('Scheduled run id=%s status=%s',run.id,run.status)
        except (RunConflict,PolicyNotActive,AllocationError,MatchingInputError,ValueError) as exc:
            logging.warning('Schedule skipped/failed: %s',type(exc).__name__)
        if args.once: return
        time.sleep(15)
if __name__=='__main__': main()
