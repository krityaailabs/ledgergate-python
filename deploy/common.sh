# Shared by the cloud scripts (Section 10.4, 10.5). Sourced, not run.
# Without --yes a script only prints the commands it would run: read them first.
run() {
  # Print the command with the generated secrets hidden: a key on screen ends up in recordings and logs.
  local shown="$*" v
  for v in "${SECRET:-}" "${LAB:-}"; do
    case "$v" in ''|'<generated>') ;; *) shown=${shown//"$v"/<hidden>} ;; esac
  done
  printf '+ %s\n' "$shown"
  if [ "${YES:-}" = 1 ]; then "$@" || { echo "failed: $1" >&2; exit 1; }; fi
}
need() { [ -n "${!1:-}" ] || { echo "set $1 first (see the Section 10 handout)" >&2; exit 2; }; }
case " $* " in *" --yes "*) YES=1 ;; *) YES=0; echo "Dry run: nothing is created. Add --yes to run these commands." ;; esac
