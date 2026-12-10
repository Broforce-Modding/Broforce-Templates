---
name: thunderstore-release
description: Release a Broforce mod, bro or library on Thunderstore, or a new version of one: its icon, description, categories and README, `bt package`, previewing its page, and the upload. Use for any of these, even when the skill isn't named.
---

# Thunderstore Release

A step names a section of one of these docs by its heading: read that section, fetching a doc that has a URL.

- **Wiki:** https://raw.githubusercontent.com/wiki/alexneargarder/BroforceMods/Releasing-on-Thunderstore.md
- **bt doc:** https://raw.githubusercontent.com/Broforce-Modding/Broforce-Templates/master/Scripts/src/broforce_tools/AGENTS.md
- **Modding facts:** https://raw.githubusercontent.com/Broforce-Modding/Broforce-Templates/master/.claude/skills/broforce-modding/references/build-and-release.md
- **Repo rules:** the root `AGENTS.md` of the repo being released, when it has one.

For a release, run every step in order. For part of one, run step 1 and that part's steps, then step 8 when they changed anything the preview shows.

1. **Release folder.** Find the project's release folder by bt doc › Projects. When it has no `manifest.json`, run `bt init-thunderstore` with the person's Thunderstore team as its namespace; a person with no team makes one per Wiki's opening paragraphs.
2. **Release order.** Check the dependencies per Modding facts › Thunderstore dependencies and Wiki › Dependencies. When one of the person's own packages must be released first, release it through this procedure, then continue here.
3. **Version and changelog.** Set the version and write the changelog per Repo rules › Changelogs, or with no Repo rules, Wiki › Changelog and version number; for a new version, also per Wiki › Updating a release.
4. **Icon.** Skip this step when `icon.png` isn't `bt init-thunderstore`'s placeholder and the person hasn't asked for a new icon.
   - When the person gives art for it, or `pixel-art` can't run: make it by hand in the style of the `icon.png` in the repo's other release folders, per Wiki › Icon. Scale pixel art up by the largest whole factor that fits 256×256, with nearest-neighbor, and center it on a 256×256 canvas; crop other art larger than 256×256 to a square and resize it to 256×256.
   - Otherwise: invoke the `pixel-art` skill for the release folder's `icon.png` as a 256×256 image. Copy the `Scaled:` file it returns over `icon.png`, and the `Image:` file over the drawing file it staged beside `icon.png` (the stage JSON's `asset.file`, recorded as `asset_path` in the case's `case.json`), and commit both. Keep the `Case:` directory for step 8.
5. **Description.** Write `manifest.json`'s `description` per Wiki › Package format.
6. **README.** Write the release folder's `README.md` per Wiki › README and Repo rules › Releases.
7. **Categories.** Pick the categories per Wiki › Categories.
8. **Preview.** Run `python3 <skill dir>/scripts/preview_package.py RELEASE_FOLDER --out OUTPUT_DIR [--team TEAM] [--category CATEGORY ...]`, on Windows with `py` in place of `python3`, or `python` where `py` is missing. `<skill dir>` is the folder holding this file, and OUTPUT_DIR a new folder outside the repo, the same one on a rerun. Pass step 7's categories, and `--team` only when the person's team isn't the manifest's `author`.
   - Exit 2: fix what the error names, the command or a release-folder file, and rerun.
   - Exit 1, a missing stylesheet class, a failed fetch or a refused render: delete OUTPUT_DIR if it exists, then fix a refused render's file in its step and rerun from there; for the others, give the person the lines it printed, without the page path, and stop.
   - Exit 0: the page is built. Each stdout line before the page path is a finding in the file it names: fix it there, push each image that is in the repo, and rerun this step.
   - With no findings, have the person open `OUTPUT_DIR/index.html` in a browser and review the card, header, README and changelog. On a rejected icon from `pixel-art`, invoke `pixel-art`'s Feedback entry with step 4's `Case:` directory and the person's critique verbatim, copy what it returns as step 4 says, then rerun this step. Fix any other rejection in its step and rerun from there. Delete OUTPUT_DIR once the person accepts the preview.
9. **Package.** Run `bt package "<project>" --check` per bt doc › Dependencies and bt package. Fix each failure, and each warning the person doesn't accept, then rerun from the earliest step whose file the fix changed, or this step. With none left, run `bt package "<project>"`.
10. **Test the zip** per Wiki › Testing the zip. On a failure, fix its cause and rerun from step 9, adding `--overwrite` to `bt package`.
11. **Commit.** Commit, tag and push the release per Repo rules › Commits and Repo rules › Releases.
12. **Upload.** The person uploads the zip on thunderstore.io under their team, with step 7's categories, per Wiki › Uploading.
13. **Live page.** Once the time Wiki › After uploading gives for an upload to show has passed, compare the live page's icon with the release folder's `icon.png`, its README images with the release folder's `README.md`, its categories with step 7's, and its dependencies with `manifest.json`'s. Fix each difference on the package page where Wiki › Updating a release or Wiki › Categories allows it, else with a new version through this procedure. A page reading "Package rejected" goes per Wiki › Rejected uploads.
