#!/usr/bin/env bash
# Builds a small copy of the Toolbox database that holds only some states, so it can serve as a test database.
# Runs INSIDE the db container; scripts/subset-test-db.ps1 copies it in and calls it. Settings come from the
# environment (the PowerShell wrapper sets them):
#
#   ACTION         inspect | build | swap | dropfull
#   PGUSER, PGPASSWORD, SRC_DB       the database to read (never changed by inspect or build)
#   STATES         comma list, default kebbi,sokoto,borno,kano,zamfara  (matched without regard to case, and
#                  "Kano State" counts as Kano)
#   STATE_COLS     column names that hold the state, default statename
#   MAX_WHOLE_MB   a table with no state column is copied whole when it is at most this big (default 50)
#   COPY_WHOLE     comma list of tables to copy whole whatever their size or columns (schema.table or table)
#   EMPTY_TABLES   comma list of tables to create but leave empty
#   DST_DB         the new database (default <SRC_DB>_subset)
#   BACKUP_DB      the name the full database gets when swapped out (default <SRC_DB>_full)
#   FORCE=1        build: drop DST_DB first if it exists. swap: disconnect anyone still connected.
#   CONFIRM=DROP   dropfull: required
#
# What each action does:
#   inspect   read-only. Lists every table, what would be done to it, and how many rows would be kept.
#   build     creates DST_DB beside the original: tables, then the filtered rows, then indexes and constraints,
#             then checks the row counts. The original is only read.
#   swap      renames the original to BACKUP_DB and the new one to SRC_DB, so the app picks it up unchanged.
#             Reversible: rename them back.
#   dropfull  deletes BACKUP_DB for good, which frees the space inside the volume.

set -uo pipefail

ACTION="${ACTION:-inspect}"
SRC_DB="${SRC_DB:-}"
DST_DB="${DST_DB:-${SRC_DB}_subset}"
BACKUP_DB="${BACKUP_DB:-${SRC_DB}_full}"
STATES="${STATES:-kebbi,sokoto,borno,kano,zamfara}"
STATE_COLS="${STATE_COLS:-statename}"
MAX_WHOLE_MB="${MAX_WHOLE_MB:-50}"
COPY_WHOLE="${COPY_WHOLE:-}"
EMPTY_TABLES="${EMPTY_TABLES:-}"
FORCE="${FORCE:-0}"
CONFIRM="${CONFIRM:-}"
export PGUSER PGPASSWORD

die() { echo "ERROR: $1" >&2; exit "${2:-1}"; }
ident_ok() { [[ "$1" =~ ^[A-Za-z0-9_]+$ ]]; }
PSQL=(psql -X -q -v ON_ERROR_STOP=1)

[[ -n "$SRC_DB" ]] || die "SRC_DB is not set."
for name in "$SRC_DB" "$DST_DB" "$BACKUP_DB"; do ident_ok "$name" || die "Database name '$name' has characters other than letters, digits and underscore."; done
[[ "$SRC_DB" != "$DST_DB" ]] || die "DST_DB must differ from SRC_DB."

# --- the states -----------------------------------------------------------------------------------------------------
declare -a STATE_LIST=()
IFS=',' read -r -a raw_states <<< "$STATES"
for s in "${raw_states[@]}"; do
  s="$(echo "$s" | tr '[:upper:]' '[:lower:]' | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//')"
  [[ -z "$s" ]] && continue
  [[ "$s" =~ ^[a-z][a-z\ -]*$ ]] || die "State '$s' has characters other than letters, spaces and hyphens."
  STATE_LIST+=("$s")
done
[[ ${#STATE_LIST[@]} -gt 0 ]] || die "No states given."
ARR="ARRAY["
for s in "${STATE_LIST[@]}"; do ARR+="'$s',"; done
ARR="${ARR%,}]::text[]"

# lower(btrim(...)) of a state column with a trailing "State" word removed, so "Kano State" matches kano.
NORM_TEMPLATE=$(cat <<'EOF'
lower(btrim(regexp_replace(COLX, '[[:space:]]+state[[:space:]]*$', '', 'i')))
EOF
)
norm() { local q; q=$(printf '"%s"' "${1//\"/\"\"}"); echo "${NORM_TEMPLATE//COLX/$q}"; }

fmt_n() { printf "%'d" "$1" 2>/dev/null || echo "$1"; }

# --- the plan: one tab-separated line per table: schema, table, bytes, plan, state column -----------------------------
# plan: F filter by state, C child of a filtered table (follows its foreign key), W copy whole, X copy whole because
# you asked for it, L large with no state column (needs a decision), E empty
plan_lines() {
  local maxb
  maxb=$(awk -v m="$MAX_WHOLE_MB" 'BEGIN { printf "%.0f", m * 1024 * 1024 }')
  "${PSQL[@]}" -At -F $'\t' -d "$SRC_DB" -v maxb="$maxb" -v whole="$COPY_WHOLE" -v empt="$EMPTY_TABLES" -v scols="$STATE_COLS" <<'SQL'
WITH lists AS (
  SELECT string_to_array(lower(replace(:'empt', ' ', '')), ',') AS e,
         string_to_array(lower(replace(:'whole', ' ', '')), ',') AS w,
         string_to_array(lower(replace(:'scols', ' ', '')), ',') AS s
), t AS (
  SELECT n.nspname, c.relname, c.oid,
         pg_total_relation_size(c.oid) AS bytes,
         (lower(n.nspname || '.' || c.relname) = ANY (l.e) OR (n.nspname = 'public' AND lower(c.relname) = ANY (l.e))) AS is_empty,
         (lower(n.nspname || '.' || c.relname) = ANY (l.w) OR (n.nspname = 'public' AND lower(c.relname) = ANY (l.w))) AS is_whole,
         (SELECT a.attname FROM pg_attribute a
           WHERE a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
             AND lower(a.attname) = ANY (l.s)
             AND a.atttypid IN ('text'::regtype, 'varchar'::regtype, 'bpchar'::regtype)
           ORDER BY a.attnum LIMIT 1) AS statecol
    FROM pg_class c
    JOIN pg_namespace n ON n.oid = c.relnamespace
    CROSS JOIN lists l
   WHERE c.relkind IN ('r', 'p') AND NOT c.relispartition
     AND n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast', 'tiger', 'tiger_data', 'topology')
     AND n.nspname NOT LIKE 'pg_temp%' AND n.nspname NOT LIKE 'pg_toast_temp%'
     AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid = 'pg_class'::regclass AND d.objid = c.oid AND d.deptype = 'e')
)
SELECT nspname, relname, bytes,
       CASE WHEN is_empty THEN 'E'
            WHEN is_whole THEN 'X'
            WHEN statecol IS NOT NULL THEN 'F'
            WHEN bytes <= :maxb THEN 'W'
            ELSE 'L' END,
       coalesce(statecol, '')
  FROM t ORDER BY nspname, relname;
SQL
}

# --- the plan, held in memory: PLAN[schema.table], COL[...] (state column), FKUSE[...] (child tables), BYTES[...] ----------
declare -A PLAN COL FKUSE BYTES FKS
declare -a KEYS=()

fk_lines() {
  "${PSQL[@]}" -At -F '|' -d "$SRC_DB" <<'SQL'
SELECT cn.nspname, c.relname, a.attname, pn.nspname, p.relname, pa.attname
  FROM pg_constraint k
  JOIN pg_class c ON c.oid = k.conrelid JOIN pg_namespace cn ON cn.oid = c.relnamespace
  JOIN pg_class p ON p.oid = k.confrelid JOIN pg_namespace pn ON pn.oid = p.relnamespace
  JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum = k.conkey[1]
  JOIN pg_attribute pa ON pa.attrelid = p.oid AND pa.attnum = k.confkey[1]
 WHERE k.contype = 'f' AND cardinality(k.conkey) = 1
 ORDER BY 1, 2, 3;
SQL
}

load_plan() {
  local s t bytes plan col key
  while IFS=$'\t' read -r s t bytes plan col; do
    [[ -z "${t:-}" ]] && continue
    if ! { ident_ok "$s" && ident_ok "$t"; }; then echo "  (skipped $s.$t: unusual characters in the name)" >&2; continue; fi
    key="$s.$t"; KEYS+=("$key"); PLAN[$key]="$plan"; COL[$key]="$col"; BYTES[$key]="$bytes"
  done < <(plan_lines)
  local cs ct ccol ps pt pcol
  while IFS='|' read -r cs ct ccol ps pt pcol; do
    [[ -z "${ct:-}" ]] && continue
    FKS["$cs.$ct"]+="$ccol|$ps|$pt|$pcol"$'\n'
  done < <(fk_lines)
  # A table with no state column but a foreign key to a table that is filtered is filtered through that key, so no row
  # is left pointing at a parent that was not copied. Repeats so a grandchild follows its parent's parent.
  local changed=1 pass=0 fcol pp
  while [[ $changed -eq 1 && $pass -lt 8 ]]; do
    changed=0; pass=$((pass + 1))
    for key in "${KEYS[@]}"; do
      [[ "${PLAN[$key]}" == "W" || "${PLAN[$key]}" == "L" ]] || continue
      while IFS='|' read -r fcol ps pt pcol; do
        [[ -z "$fcol" ]] && continue
        pp="${PLAN["$ps.$pt"]:-}"
        if [[ "$pp" == "F" || "$pp" == "C" ]]; then PLAN[$key]="C"; FKUSE[$key]="$fcol|$ps|$pt|$pcol"; changed=1; break; fi
      done <<< "${FKS[$key]:-}"
    done
  done
}

# The WHERE condition that keeps a table's wanted rows (a state match, or a match on its parent's kept keys).
filter_for() {
  local key="$1" fcol ps pt pcol
  if [[ "${PLAN[$key]}" == "F" ]]; then
    echo "$(norm "${COL[$key]}") = ANY ($ARR)"
  else
    IFS='|' read -r fcol ps pt pcol <<< "${FKUSE[$key]}"
    echo "(\"$fcol\" IN (SELECT \"$pcol\" FROM \"$ps\".\"$pt\" WHERE $(filter_for "$ps.$pt")) OR \"$fcol\" IS NULL)"
  fi
}

# --- count rows for one table: prints  total<TAB>kept<TAB>missing states ---------------------------------------------
count_src() {  # key
  local key="$1" s t
  s="${key%%.*}"; t="${key#*.}"
  case "${PLAN[$key]}" in
    F)
      local n; n="$(norm "${COL[$key]}")"
      "${PSQL[@]}" -At -F $'\t' -d "$SRC_DB" <<SQL
SELECT (SELECT count(*) FROM "$s"."$t"),
       (SELECT count(*) FROM "$s"."$t" WHERE $n = ANY ($ARR)),
       (SELECT coalesce(string_agg(u.st, ','), '') FROM unnest($ARR) AS u(st)
         WHERE NOT EXISTS (SELECT 1 FROM "$s"."$t" WHERE $n = u.st));
SQL
      ;;
    C)
      "${PSQL[@]}" -At -F $'\t' -d "$SRC_DB" <<SQL
SELECT (SELECT count(*) FROM "$s"."$t"), (SELECT count(*) FROM "$s"."$t" WHERE $(filter_for "$key")), '';
SQL
      ;;
    E) printf '0\t0\t\n' ;;
    *) "${PSQL[@]}" -At -F $'\t' -d "$SRC_DB" -c "SELECT count(*), count(*), '' FROM \"$s\".\"$t\"" ;;
  esac
}

human() { "${PSQL[@]}" -At -d postgres -c "SELECT pg_size_pretty($1::bigint)"; }

# --- inspect -------------------------------------------------------------------------------------------------------
do_inspect() {
  load_plan
  echo "States kept: ${STATE_LIST[*]}   (state column: $STATE_COLS)"
  echo "Tables without a state column are copied whole up to ${MAX_WHOLE_MB} MB, or filtered through a foreign key to a filtered table."
  echo
  printf '%-34s %-6s %10s %14s %14s  %s\n' TABLE PLAN SIZE ROWS KEPT NOTE
  local undecided=() key counts total kept missing note via
  for key in "${KEYS[@]}"; do
    counts="$(count_src "$key")" || { echo "  (could not count $key)"; continue; }
    IFS=$'\t' read -r total kept missing <<< "$counts"
    note=""
    case "${PLAN[$key]}" in
      F) note="filtered on ${COL[$key]}"; [[ -n "$missing" ]] && note+="; NO ROWS for: $missing" ;;
      C) via="${FKUSE[$key]}"; note="follows foreign key $(echo "$via" | cut -d'|' -f1) to $(echo "$via" | cut -d'|' -f2,3 | tr '|' '.')" ;;
      W) note="copied whole" ;;
      X) note="copied whole (asked for)" ;;
      E) note="created empty" ;;
      L) note="LARGE, no state column, no foreign key to a filtered table: needs a decision"; undecided+=("$key") ;;
    esac
    printf '%-34s %-6s %10s %14s %14s  %s\n' "$key" "${PLAN[$key]}" "$(human "${BYTES[$key]}")" "$(fmt_n "$total")" "$(fmt_n "$kept")" "$note"
  done
  echo
  echo "Database size now: $(human "(SELECT pg_database_size('$SRC_DB'))")"
  if [[ ${#undecided[@]} -gt 0 ]]; then
    echo
    echo "These tables are large and have no way to tell which state a row belongs to, so the script will not guess:"
    for u in "${undecided[@]}"; do echo "   $u"; done
    echo "Decide for each: copy it whole (-CopyWhole name), leave it empty (-EmptyTables name), or tell me which column"
    echo "links it to a state. The build step refuses to run until every one is decided."
    return 3
  fi
  return 0
}

# --- build ---------------------------------------------------------------------------------------------------------
db_exists() { [[ "$("${PSQL[@]}" -At -d postgres -c "SELECT 1 FROM pg_database WHERE datname = '$1'")" == "1" ]]; }

do_build() {
  local undecided=() key
  load_plan
  for key in "${KEYS[@]}"; do [[ "${PLAN[$key]}" == "L" ]] && undecided+=("$key"); done
  if [[ ${#undecided[@]} -gt 0 ]]; then
    echo "Not building: these large tables have no state column and need a decision: ${undecided[*]}" >&2
    echo "Run the inspect step to see them, then pass -CopyWhole or -EmptyTables for each." >&2
    exit 3
  fi
  db_exists "$SRC_DB" || die "The database $SRC_DB does not exist."
  if db_exists "$DST_DB"; then
    [[ "$FORCE" == "1" ]] || die "$DST_DB already exists. Use -Force to drop it and build again." 2
    echo "Dropping the earlier $DST_DB (-Force)"
    "${PSQL[@]}" -d postgres -c "DROP DATABASE \"$DST_DB\" WITH (FORCE)"
  fi

  echo "== 1/6 creating $DST_DB and the table definitions"
  "${PSQL[@]}" -d postgres -c "CREATE DATABASE \"$DST_DB\" TEMPLATE template0"
  local excl=(--exclude-schema=tiger --exclude-schema=tiger_data --exclude-schema=topology)
  pg_dump -d "$SRC_DB" --section=pre-data "${excl[@]}" | "${PSQL[@]}" -d "$DST_DB" -o /dev/null \
    || die "Could not create the table definitions in $DST_DB. It is left in place so you can look at it."

  echo "== 2/6 copying rows"
  local s t cols sel failed=0
  for key in "${KEYS[@]}"; do
    [[ "${PLAN[$key]}" == "E" ]] && continue
    s="${key%%.*}"; t="${key#*.}"
    cols="$("${PSQL[@]}" -At -d "$SRC_DB" -c "SELECT string_agg(format('%I', attname), ', ' ORDER BY attnum) FROM pg_attribute WHERE attrelid = format('%I.%I', '$s', '$t')::regclass AND attnum > 0 AND NOT attisdropped AND attgenerated = ''")"
    if [[ "${PLAN[$key]}" == "F" || "${PLAN[$key]}" == "C" ]]; then
      sel="SELECT $cols FROM \"$s\".\"$t\" WHERE $(filter_for "$key")"
    else
      sel="SELECT $cols FROM \"$s\".\"$t\""
    fi
    printf '   %-40s' "$key"
    "${PSQL[@]}" -d "$SRC_DB" -c "COPY ($sel) TO STDOUT" | "${PSQL[@]}" -d "$DST_DB" -c "COPY \"$s\".\"$t\" ($cols) FROM STDIN"
    if [[ "${PIPESTATUS[0]}" -ne 0 || "${PIPESTATUS[1]}" -ne 0 ]]; then echo " FAILED"; failed=$((failed + 1)); else echo " ok"; fi
  done
  [[ $failed -eq 0 ]] || die "$failed table(s) failed to copy. $DST_DB is left in place; the original is untouched." 4

  echo "== 3/6 setting sequences past the copied rows"
  "${PSQL[@]}" -d "$DST_DB" <<'SQL'
DO $$
DECLARE r record;
BEGIN
  FOR r IN
    SELECT format('%I.%I', sn.nspname, s.relname) AS seq, format('%I.%I', tn.nspname, t.relname) AS tbl, a.attname
      FROM pg_depend d
      JOIN pg_class s ON s.oid = d.objid AND s.relkind = 'S'
      JOIN pg_namespace sn ON sn.oid = s.relnamespace
      JOIN pg_class t ON t.oid = d.refobjid
      JOIN pg_namespace tn ON tn.oid = t.relnamespace
      JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = d.refobjsubid
     WHERE d.classid = 'pg_class'::regclass AND d.refclassid = 'pg_class'::regclass AND d.deptype IN ('a', 'i')
  LOOP
    EXECUTE format('SELECT setval(%L, coalesce((SELECT max(%I) FROM %s), 1), (SELECT count(*) > 0 FROM %s))', r.seq, r.attname, r.tbl, r.tbl);
  END LOOP;
END $$;
SQL

  echo "== 4/6 indexes and constraints"
  local log="/tmp/subset-postdata.log"
  pg_dump -d "$SRC_DB" --section=post-data "${excl[@]}" | psql -X -q -d "$DST_DB" -o /dev/null > "$log" 2>&1
  local errs; errs="$(grep -c '^ERROR\|^psql:.*ERROR' "$log" 2>/dev/null || true)"
  if [[ "${errs:-0}" -gt 0 ]]; then
    echo "   $errs statement(s) failed. Most often a foreign key whose parent rows are in a state that was left out:"
    grep 'ERROR\|DETAIL' "$log" | head -n 24 | sed 's/^/     /'
  else
    echo "   all applied"
  fi
  "${PSQL[@]}" -At -d "$DST_DB" -c "SELECT format('REFRESH MATERIALIZED VIEW %I.%I', schemaname, matviewname) FROM pg_matviews" \
    | while read -r stmt; do [[ -n "$stmt" ]] && { "${PSQL[@]}" -d "$DST_DB" -c "$stmt" >/dev/null 2>&1 && echo "   refreshed: ${stmt#REFRESH MATERIALIZED VIEW }" || echo "   could not refresh: ${stmt#REFRESH MATERIALIZED VIEW }"; }; done

  echo "== 5/6 analysing"
  "${PSQL[@]}" -d "$DST_DB" -c "ANALYZE"

  echo "== 6/6 checking row counts against the original"
  local mism=0 total kept missing have want
  printf '   %-38s %14s %14s\n' TABLE EXPECTED COPIED
  for key in "${KEYS[@]}"; do
    s="${key%%.*}"; t="${key#*.}"
    IFS=$'\t' read -r total kept missing <<< "$(count_src "$key")"
    want="$kept"
    have="$("${PSQL[@]}" -At -d "$DST_DB" -c "SELECT count(*) FROM \"$s\".\"$t\"")"
    if [[ "$have" == "$want" ]]; then
      printf '   %-38s %14s %14s\n' "$key" "$(fmt_n "$want")" "$(fmt_n "$have")"
    else
      printf '   %-38s %14s %14s   <-- DIFFERENT\n' "$key" "$(fmt_n "$want")" "$(fmt_n "$have")"; mism=$((mism + 1))
    fi
  done
  echo
  echo "Original $SRC_DB: $(human "(SELECT pg_database_size('$SRC_DB'))")    New $DST_DB: $(human "(SELECT pg_database_size('$DST_DB'))")"
  if [[ $mism -gt 0 ]]; then echo "$mism table(s) differ. Do not swap until that is understood." >&2; exit 4; fi
  echo "Row counts match. Nothing has been changed in $SRC_DB. Next: stop the app and run the swap step."
}

# --- swap / dropfull -----------------------------------------------------------------------------------------------
others() { "${PSQL[@]}" -At -d postgres -c "SELECT count(*) FROM pg_stat_activity WHERE datname IN ('$SRC_DB', '$DST_DB') AND pid <> pg_backend_pid()"; }

do_swap() {
  db_exists "$SRC_DB" || die "$SRC_DB does not exist."
  db_exists "$DST_DB" || die "$DST_DB does not exist. Run the build step first."
  db_exists "$BACKUP_DB" && die "$BACKUP_DB already exists. Drop it or pass another BACKUP_DB." 2
  local n; n="$(others)"
  if [[ "$n" != "0" ]]; then
    [[ "$FORCE" == "1" ]] || die "$n connection(s) are still open on $SRC_DB or $DST_DB (the app, a SQL tool). Stop them, or use -Force to disconnect them." 5
    "${PSQL[@]}" -At -d postgres -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname IN ('$SRC_DB', '$DST_DB') AND pid <> pg_backend_pid()" >/dev/null
    sleep 1
  fi
  "${PSQL[@]}" -d postgres -c "ALTER DATABASE \"$SRC_DB\" RENAME TO \"$BACKUP_DB\"" || die "Could not rename $SRC_DB."
  if ! "${PSQL[@]}" -d postgres -c "ALTER DATABASE \"$DST_DB\" RENAME TO \"$SRC_DB\""; then
    "${PSQL[@]}" -d postgres -c "ALTER DATABASE \"$BACKUP_DB\" RENAME TO \"$SRC_DB\""
    die "Could not rename $DST_DB; the original name was put back." 
  fi
  echo "Done. $SRC_DB is now the trimmed database ($(human "(SELECT pg_database_size('$SRC_DB'))")). The full one is kept as $BACKUP_DB ($(human "(SELECT pg_database_size('$BACKUP_DB'))"))."
  echo "To undo: stop the app, then rename $SRC_DB to ${SRC_DB}_trimmed and $BACKUP_DB back to $SRC_DB."
}

do_dropfull() {
  db_exists "$BACKUP_DB" || die "$BACKUP_DB does not exist, nothing to drop."
  [[ "$CONFIRM" == "DROP" ]] || die "Dropping $BACKUP_DB deletes the full data for good. Pass the confirmation to go ahead." 2
  "${PSQL[@]}" -d postgres -c "DROP DATABASE \"$BACKUP_DB\" WITH (FORCE)"
  echo "Dropped $BACKUP_DB. $SRC_DB is now $(human "(SELECT pg_database_size('$SRC_DB'))")."
}

case "$ACTION" in
  inspect)  do_inspect ;;
  build)    do_build ;;
  swap)     do_swap ;;
  dropfull) do_dropfull ;;
  *) die "Unknown ACTION '$ACTION'." ;;
esac
