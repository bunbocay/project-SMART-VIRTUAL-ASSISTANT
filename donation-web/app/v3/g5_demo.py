"""Create a NEW isolated synthetic DB for G5 UI only; never activate an existing DB."""
import argparse,getpass,os
from pathlib import Path
from app.v3 import database as db
from app.v3.auth import create_admin,utc
from app.v3.compatibility import POLICY_VERSION,VN
from app.v3.allocation_service import put_setting
from datetime import datetime,timezone

def build_demo(path:Path,password:str):
    path=path.expanduser().resolve()
    if path.exists():raise ValueError('Choose a new database path; refusing existing DB')
    if len(password)<10:raise ValueError('Password must have at least 10 characters')
    path.parent.mkdir(parents=True,exist_ok=True)
    # Exclusive creation; never race into an existing database.
    fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    os.close(fd)
    db.DB_PATH=path
    db.initialize();create_admin('demo_admin','Admin G5 Demo',password)
    now=utc();period=datetime.now(timezone.utc).astimezone(VN).strftime('%Y-%m')
    with db.get_db(write=True) as c:
        admin=c.execute("SELECT id FROM users WHERE username='demo_admin'").fetchone()[0]
        def actor(username,role):return c.execute('INSERT INTO users(username,display_name,password_hash,role) VALUES(?,?,?,?)',(username,username,'synthetic-disabled-login',role)).lastrowid
        donor=actor('demo_donor','DONOR'); recs=[actor('demo_recipient1','RECIPIENT'),actor('demo_recipient2','RECIPIENT')]
        f=c.execute('INSERT INTO donation_forms(donor_id) VALUES(?)',(donor,)).lastrowid
        line=c.execute("INSERT INTO donation_lines(donation_id,line_order,item_type_id,subtype,attributes_json,condition,quantity,approved_quantity) VALUES(?,1,'NOTEBOOK','GRID','{}','GOOD',4,4)",(f,)).lastrowid
        c.execute("INSERT INTO review_records(donation_id,revision,admin_id,source,decision,reason) VALUES(?,1,?,'ADMIN','APPROVED','Synthetic demo fixture')",(f,admin))
        c.execute("UPDATE donation_forms SET status='APPROVED',approved_at=? WHERE id=?",(now,f))
        c.execute("INSERT INTO inventory_lots(donation_line_id,item_type_id,subtype,attributes_json,condition,approved_quantity) VALUES(?,'NOTEBOOK','GRID','{}','GOOD',4)",(line,))
        for i,rec in enumerate(recs):
            f=c.execute("INSERT INTO request_forms(recipient_id,purpose) VALUES(?,'Synthetic demo')",(rec,)).lastrowid
            line=c.execute("INSERT INTO request_lines(request_id,line_order,item_type_id,requirements_json,min_condition,quantity,approved_quantity,token_cost) VALUES(?,1,'NOTEBOOK','{}','USABLE',4,4,1)",(f,)).lastrowid
            c.execute("INSERT INTO ai_assessments(request_id,revision,status,provider,model,result_json) VALUES(?,1,'PASS','synthetic','fixture','{}')",(f,))
            c.execute("INSERT INTO review_records(request_id,revision,source,decision,reason) VALUES(?,1,'AUTO','APPROVED','Synthetic fixture')",(f,))
            c.execute("INSERT INTO token_events(request_line_id,kind,amount,event_key,period) VALUES(?,'HOLD',4,?,?)",(line,f'demo-hold:{line}',period))
            c.execute("UPDATE request_forms SET status='APPROVED',approved_at=? WHERE id=?",(now,f))
        for k,v in [('policy_status','ACTIVE'),('g5_policy_version',POLICY_VERSION),('min_expiry_days',7),('scheduled_algorithm',None)]:put_setting(c,k,v)
    return path

def main():
    p=argparse.ArgumentParser();p.add_argument('--db',required=True,type=Path);args=p.parse_args()
    if args.db.exists():p.error('DB already exists; choose a new path')
    pwd=getpass.getpass('Choose local demo admin password (>=10 chars): ')
    if pwd!=getpass.getpass('Repeat password: '):p.error('Passwords differ')
    path=build_demo(args.db,pwd)
    print('Synthetic demo only. No real data. Username: demo_admin. DB:',path)
if __name__=='__main__':main()
