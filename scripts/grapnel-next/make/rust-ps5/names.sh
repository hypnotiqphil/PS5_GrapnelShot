# names.sh <library> <asks|has>: what a static library asks of whoever links it, or the names it has for them (sourced or run)
names() {
    case $2 in
    asks) nm "$1" 2>/dev/null | awk 'NF>=2 && $(NF-1) ~ /^[Uwv]$/ {u[$NF]=1} NF>=3 && $(NF-1) !~ /^[Uwv]$/ {d[$NF]=1} END{for (n in u) if (!(n in d)) print n}' | LC_ALL=C sort ;;
    has) nm -g --defined-only "$1" 2>/dev/null | awk '$2=="T"{print $3}' | grep -E '^(game_|hos_|rx_|rh_|renhdrum_|mod_)' | LC_ALL=C sort -u ;;
    esac
}
[ "${BASH_SOURCE[0]}" != "$0" ] || names "$@"
