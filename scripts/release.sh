#!/bin/bash
set -euo pipefail
cd "$(dirname "$(realpath "$0")")/.."
repo=jackal-kr/synology-image-assistant
name=synology-image-assistant
fail() { echo "ERROR: $*" >&2; exit 1; }
confirm() { local answer; read -r -p "$1 [y/N] " answer; [[ "$answer" == y || "$answer" == Y ]] || fail 'Cancelled'; }
[[ $(git branch --show-current) == main ]] || fail 'Switch to main first.'
for url in "$(git remote get-url origin)" "$(git remote get-url --push origin)"; do
    case "$url" in
        "https://github.com/$repo"|"https://github.com/$repo.git"|"git@github.com:$repo"|"git@github.com:$repo.git"|"ssh://git@github.com/$repo.git") ;;
        *) fail 'Unexpected origin URL. Check git remote -v.' ;;
    esac
done
case "${1:-}" in
push)
    git fetch origin main
    git merge-base --is-ancestor origin/main HEAD || fail 'Remote main has changes. Integrate them first.'
    if [[ -n $(git status --porcelain) ]]; then
        [[ -n ${2:-} ]] || fail 'Commit message required.'
        git status --short
        git diff --stat
        confirm 'Stage ALL non-ignored changes, commit and push to GitHub?'
        git add -A
        git diff --cached --stat
        git diff --cached --quiet || git commit -m "$2"
    else
        confirm 'Push current main to GitHub?'
    fi
    git push -u origin main
    ;;
publish)
    command -v gh >/dev/null || fail 'Install GitHub CLI (sudo apt install gh).'
    gh auth status --hostname github.com
    [[ -z $(git status --porcelain) ]] || fail 'Commit and push changes first (task 2).'
    version=$(cat VERSION)
    [[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || fail 'VERSION must be X.Y.Z.'
    tag=v$version
    git fetch origin main
    head=$(git rev-parse HEAD)
    [[ "$head" == "$(git rev-parse origin/main)" ]] || fail 'Local and remote main differ. Run task 2 first.'
    if gh release view "$tag" --repo "$repo" >/dev/null 2>&1; then fail "Release $tag already exists; bump VERSION instead."; fi
    remote_tag=$(git ls-remote --tags origin "refs/tags/$tag" "refs/tags/$tag^{}")
    if [[ -n "$remote_tag" ]]; then
        resolved=$(printf '%s\n' "$remote_tag" | tail -n 1 | cut -f1)
        [[ "$resolved" == "$head" ]] || fail 'Remote tag points to a different commit.'
    fi
    if git show-ref --verify --quiet "refs/tags/$tag"; then
        [[ $(git rev-list -n 1 "$tag") == "$head" ]] || fail 'Local tag points to a different commit.'
    fi
    out="$PWD/dist"; mkdir -p "$out"
    work=$(mktemp -d); trap 'rm -rf "$work"' EXIT
    git archive --format=tar HEAD | tar -xf - -C "$work"
    bash "$work/scripts/build-deb.sh" "$out"
    git archive --format=zip --prefix="$name/" -o "$out/$name-$version-source.zip" HEAD
    deb="${name}_${version}_all.deb"; src="$name-$version-source.zip"; sums="$name-$version-SHA256SUMS.txt"
    [[ $(dpkg-deb -f "$out/$deb" Version) == "$version" ]] || fail 'Package version mismatch.'
    (cd "$out"; sha256sum "$deb" "$src" > "$sums"; sha256sum -c "$sums")
    awk -v v="$version" '/^## / {if(found) exit; if(index($0,"[" v "]")) {found=1; next}} found {print}' "$work/CHANGELOG.md" > "$work/notes.md"
    [[ -n $(tr -d '[:space:]' < "$work/notes.md") ]] || fail 'Add a changelog section for VERSION before publishing.'
    cat "$work/notes.md"
    echo "Release $tag from $head to $repo"
    confirm 'Publish this GitHub release and its three assets?'
    if [[ -z "$remote_tag" ]]; then
        if ! git show-ref --verify --quiet "refs/tags/$tag"; then git tag -a "$tag" -m "Release $version" "$head"; fi
        git push origin "refs/tags/$tag"
    fi
    gh release create "$tag" "$out/$deb" "$out/$src" "$out/$sums" --repo "$repo" --verify-tag --title "Synology Image Assistant for Linux $version" --notes-file "$work/notes.md"
    ;;
*) fail 'Usage: release.sh push [message] | publish' ;;
esac
