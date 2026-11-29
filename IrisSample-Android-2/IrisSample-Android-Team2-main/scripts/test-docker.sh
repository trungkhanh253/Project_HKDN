#!/usr/bin/env bash
set -euo pipefail

# Run from the Bash terminal of an Android SDK container. Gradle must not write
# its build/cache files through the Windows/OneDrive bind mount.
repo_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
variant="${1:-app}"
if [[ $# -gt 0 ]]; then shift; fi
case "$variant" in
    app|server|local) project_root="$repo_root" ;;
    *) echo 'Usage: bash scripts/test-docker.sh [app] [Gradle tasks...]' >&2; exit 2 ;;
esac

sdk_root="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-}}"
if [[ -z "$sdk_root" || ! -d "$sdk_root" ]]; then
    echo 'Android SDK not found. Run inside the Android SDK container.' >&2
    exit 1
fi
export GRADLE_USER_HOME="${IRISSAMPLE_DOCKER_GRADLE_HOME:-/root/.gradle}"

test_dir="$(mktemp -d /tmp/irissample-test.XXXXXX)"
cleanup() {
    case "$test_dir" in /tmp/irissample-test.*) rm -rf -- "$test_dir" ;; esac
}
trap cleanup EXIT
results_dir="$repo_root/artifacts/docker-tests/$variant/$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$results_dir"
tar -C "$project_root" \
    --exclude='./.git' --exclude='./.gradle' --exclude='./.idea' \
    --exclude='./.vscode' --exclude='./.codex' --exclude='./.agents' \
    --exclude='./.aws' --exclude='./artifacts' --exclude='./backend' --exclude='./tmp' \
    --exclude='./android' --exclude='./docs/benchmark-results' \
    --exclude='*/local.properties' --exclude='*/build' --exclude='*.log' \
    -cf "$test_dir/source.tar" .
tar -C "$test_dir" -xf "$test_dir/source.tar"
# Existing Windows checkouts can still have CRLF until Git renormalizes them.
sed -i 's/\r$//' "$test_dir/gradlew"
printf 'sdk.dir=%s\n' "$sdk_root" > "$test_dir/local.properties"

# Use the image's installed NDK instead of downloading another version just to
# strip prebuilt JNI libraries. finalizeDsl runs after the project's own DSL.
ndk_root=""
if [[ -d "$sdk_root/ndk" ]]; then
    while IFS= read -r candidate; do
        if [[ -x "$candidate/toolchains/llvm/prebuilt/linux-x86_64/bin/llvm-strip" ]]; then
            ndk_root="$candidate"
        fi
    done < <(find "$sdk_root/ndk" -mindepth 1 -maxdepth 1 -type d | sort -V)
fi
# Keep Robolectric's Android runtime jars beside Gradle's persistent cache.
# A fresh container must not download the same large jars for every test run.
gradle_options=("-Dmaven.repo.local=$GRADLE_USER_HOME/robolectric-maven/repository")
if [[ -n "$ndk_root" ]]; then
    export IRISSAMPLE_TEST_NDK="$ndk_root"
    cat > "$test_dir/docker.init.gradle" <<'GRADLE'
gradle.beforeProject { project ->
    project.plugins.withId('com.android.application') {
        project.extensions.getByName('androidComponents').finalizeDsl { android ->
            def path = System.getenv('IRISSAMPLE_TEST_NDK')
            def properties = new Properties()
            new File(path, 'source.properties').withInputStream { properties.load(it) }
            android.ndkVersion = properties.getProperty('Pkg.Revision')
            android.ndkPath = path
        }
    }
}
GRADLE
    gradle_options+=(--init-script "$test_dir/docker.init.gradle")
fi

if [[ $# -eq 0 ]]; then
    set -- :app:assembleDebug :app:testDebugUnitTest :app:lintDebug :app:assembleDebugAndroidTest
fi
echo "Project: $variant; workspace: $test_dir; Gradle cache: $GRADLE_USER_HOME"
echo "NDK: ${ndk_root:-not installed}"
echo "Results: $results_dir"
cd "$test_dir"
test_exit=0
sh ./gradlew "${gradle_options[@]}" "$@" --console=plain --warning-mode all 2>&1 \
    | tee "$test_dir/gradle.log" || test_exit=$?

cp "$test_dir/gradle.log" "$results_dir/gradle.log"
for report in reports test-results; do
    if [[ -d "app/build/$report" ]]; then
        cp -R "app/build/$report" "$results_dir/$report"
    fi
done
if [[ -d app/build/outputs/apk ]]; then
    cp -R app/build/outputs/apk "$results_dir/apk"
fi
echo "Gradle exit code: $test_exit; reports: $results_dir"
exit "$test_exit"
