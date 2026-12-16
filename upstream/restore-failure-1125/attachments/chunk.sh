# usage: chunk.sh <tree> <A|B>
cd ~/camit-work/$1
X=$HOME/camit-work/x-faker:$HOME/camit-work/x-web3
if [ "$2" = A ]; then
  FILES="tests/storage/benchmarks $(ls tests/storage/test_[a-m]*.py | grep -v test_current_head_controls)"
else
  FILES="$(ls tests/storage/test_[n-z]*.py) tests/cli/test_storage_migration_commands.py tests/cli/test_storage_migrate_report_fields.py tests/policy/test_blockchain_financial_authorization.py"
fi
PYTHONPATH=src:$X timeout 580 ~/camit-venv/bin/python -m pytest $FILES -q -p no:cacheprovider -rf > ~/camit-work/v5log/$1-$2 2>&1
echo "exit $?"
grep -E "^FAILED|^ERROR|[0-9]+ (passed|failed)" ~/camit-work/v5log/$1-$2 | tail -n 6
