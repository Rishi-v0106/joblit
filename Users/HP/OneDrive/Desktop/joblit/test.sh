#!/usr/bin/env bash
# End-to-end regression suite. Assumes the server is running on :8000.
#   ./run.sh &   then   ./test.sh
set -u
BASE=${BASE:-http://localhost:8000}
RESUME=${RESUME:-sample_resume.txt}
pass=0; fail=0
chk(){ if [ "$2" = "$3" ]; then echo "  PASS  $1"; pass=$((pass+1));
       else echo "  FAIL  $1 (got '$2' want '$3')"; fail=$((fail+1)); fi; }
py(){ python3 -c "$1"; }

curl -s -X POST $BASE/api/reset >/dev/null

chk "health"        "$(curl -s $BASE/api/health | py 'import json,sys;print(json.load(sys.stdin)["status"])')" "ok"

curl -s -X POST $BASE/api/profile/resume -F "file=@$RESUME" >/tmp/jp_r.json
RID=$(py 'import json;print(json.load(open("/tmp/jp_r.json"))["resume_id"])')
chk "A1 extracts name"    "$(py 'import json;print(json.load(open("/tmp/jp_r.json"))["parsed"]["contact"]["name"])')" "Rishi Vardhan"
chk "A1 extracts years"   "$(py 'import json;print(json.load(open("/tmp/jp_r.json"))["parsed"]["total_years_experience"])')" "6.0"
chk "A1 question cap"     "$(py 'import json;print(len(json.load(open("/tmp/jp_r.json"))["questions"])<=8)')" "True"

curl -s -X POST $BASE/api/profile -H 'Content-Type: application/json' \
  -d "{\"resume_id\":$RID,\"answers\":{\"target_titles\":[\"Backend Engineer\"],\"locations\":[\"Bengaluru\",\"Remote - India\"],\"work_mode\":[\"remote\",\"hybrid\"],\"min_salary\":\"2500000\"}}" >/dev/null
chk "A1 infers seniority"  "$(curl -s $BASE/api/profile | py 'import json,sys;print(json.load(sys.stdin)["seniority"])')" "senior"

curl -s -X POST $BASE/api/jobs/discover >/tmp/jp_d.json
chk "A2 dedupes"           "$(py 'import json;d=json.load(open("/tmp/jp_d.json"));print(d["after_dedupe"]<d["fetched"])')" "True"
chk "A2 prefilters"        "$(py 'import json;d=json.load(open("/tmp/jp_d.json"));print(d["sent_to_llm"]<d["fetched"])')" "True"
chk "A2 applies rules"     "$(py 'import json;d=json.load(open("/tmp/jp_d.json"));print(len(d["rules_dropped"])>0)')" "True"
chk "A2 returns matches"   "$(curl -s $BASE/api/jobs | py 'import json,sys;print(len(json.load(sys.stdin))>0)')" "True"
chk "A2 sorts by score"    "$(curl -s $BASE/api/jobs | py 'import json,sys;m=json.load(sys.stdin);print(all(m[i]["final_score"]>=m[i+1]["final_score"] for i in range(len(m)-1)))')" "True"
chk "A2 score filter"      "$(curl -s "$BASE/api/jobs?min_score=100" | py 'import json,sys;print(len(json.load(sys.stdin)))')" "0"
chk "A2 incremental rerun" "$(curl -s -X POST $BASE/api/jobs/discover | py 'import json,sys;print(json.load(sys.stdin)["new_matches"])')" "0"

chk "A3 critiques"         "$(curl -s -X POST $BASE/api/resume/critique -H 'Content-Type: application/json' -d '{}' | py 'import json,sys;print(len(json.load(sys.stdin)["findings"])>0)')" "True"
chk "A3 grounding check"   "$(curl -s -X POST $BASE/api/resume/critique -H 'Content-Type: application/json' -d '{}' | py 'import json,sys;print(all("needs_confirmation" in f for f in json.load(sys.stdin)["findings"]))')" "True"
chk "A3 aggregates gaps"   "$(curl -s $BASE/api/resume/gaps | py 'import json,sys;print(len(json.load(sys.stdin)["frequency"])>0)')" "True"

chk "notifications fire"   "$(curl -s $BASE/api/notifications | py 'import json,sys;print(len(json.load(sys.stdin))>0)')" "True"
chk "every alert has why"  "$(curl -s $BASE/api/notifications | py 'import json,sys;print(all(n.get("why") for n in json.load(sys.stdin)))')" "True"
chk "suppresses repeats"   "$(curl -s -X POST $BASE/api/notifications/run | py 'import json,sys;print(len(json.load(sys.stdin)))')" "0"
chk "llm cache works"      "$(curl -s $BASE/api/usage | py 'import json,sys;print(json.load(sys.stdin)["cache_hits"]>0)')" "True"

chk "frontend served"      "$(curl -s -o /dev/null -w '%{http_code}' $BASE/)" "200"
printf x > /tmp/jp_tiny.txt
chk "rejects tiny file"    "$(curl -s -o /dev/null -w '%{http_code}' -X POST $BASE/api/profile/resume -F 'file=@/tmp/jp_tiny.txt')" "422"
chk "rejects bad status"   "$(curl -s -o /dev/null -w '%{http_code}' -X POST $BASE/api/jobs/1/status -H 'Content-Type: application/json' -d '{"status":"x"}')" "400"

echo; echo "  ===> $pass passed, $fail failed"
[ $fail -eq 0 ]
