# Forensic test on a VM

This checks what VanishTrace's erase actually leaves behind. Do it only in a test virtual
machine, never on your real computer. Nothing here uses real personal data.

## What you need
- A Windows test VM (a Linux VM works for most steps) with a snapshot you can go back to.
- VanishTrace copied into the VM, with its `.venv` set up (see README).
- Autopsy (free, from autopsy.com) on the host or in a second VM, to examine the disk image.
- Optional: `qemu-img` to convert the VM disk to a raw image for `search_markers`.

## Steps

1. **Snapshot the VM** so you can repeat the test.

2. **Plant markers inside the VM.** Keep the manifest outside the test folder:

   ```powershell
   .venv\Scripts\python -m tools.forensic.plant_markers C:\vt-forensic C:\vt-manifest.json
   ```

   This writes six unique `VTMARK-...` strings: a text file, a UTF-16 text file, a photo's
   EXIF artist, a Word author field, a browser-like History file and a temp file.

3. **Check the markers are visible:**

   ```powershell
   .venv\Scripts\python -m tools.forensic.search_markers --manifest C:\vt-manifest.json --folder C:\vt-forensic --out C:\vt-before.json
   ```

   Expect 6 of 6.

4. **Erase with VanishTrace** in the VM (dev mode is fine):
   - Full Erase > Delete files and folders: `C:\vt-forensic\notes` (try once without and once
     with the overwrite option, restoring the snapshot in between).
   - Vanish Erase > Remove file metadata: `C:\vt-forensic\photos\holiday.jpg` and
     `C:\vt-forensic\documents\cv.docx`.
   - For the History and temp markers, point `VT_TEST_COMPUTER` at `C:\vt-forensic` and use
     Clean this PC (Chrome history) and Temp files. Temp files must be older than 24 hours;
     change the file date or wait.

5. **Search the live folder again** (what a normal user can still see):

   ```powershell
   .venv\Scripts\python -m tools.forensic.search_markers --manifest C:\vt-manifest.json --folder C:\vt-forensic --out C:\vt-after-folder.json
   ```

6. **Shut the VM down** and make a raw image of its disk on the host. For Hyper-V:

   ```powershell
   qemu-img convert -O raw "C:\VMs\test\disk.vhdx" D:\vt-disk.raw
   ```

   (VirtualBox: `VBoxManage clonemedium disk disk.vdi disk.raw --format RAW`.)

7. **Search the raw image** (what a forensic tool can recover, including deleted space):

   ```powershell
   .venv\Scripts\python -m tools.forensic.search_markers --manifest C:\vt-manifest.json --image D:\vt-disk.raw --out D:\vt-after-image.json
   ```

8. **Examine the image in Autopsy.** New case > add a data source of type "Disk Image or VM
   File" (raw, VHD and VMDK images work). Run the Keyword Search ingest module, or use the
   keyword search box, with each marker from the manifest as an exact match. Autopsy also
   looks inside documents and in unallocated space. Note which markers it finds and where
   (allocated file, deleted file, unallocated space).

9. **Import the results into VanishTrace** (Report > Forensic check > Import), for both the
   folder and the image searches. The report shows how many markers were still found.

10. **Restore the snapshot** when done.

## What to expect
- Folder search after erasing: markers for erased items should be gone.
- Image search and Autopsy: **deleted plain-text markers are often still found** in
  unallocated space, especially without the overwrite option. This is the reason for the SSD
  warning: on a virtual disk backed by an SSD, or with TRIM, results vary.
- Stripped metadata: the rewritten file no longer has the marker, but the old copy of the
  file may still be in unallocated space.
- `search_markers` reads raw bytes only. It cannot see inside compressed files (real Word
  files are zip-compressed); Autopsy can, because it extracts text.

## Record for the report
Keep the four JSON files, the image's SHA-256 (in `vt-after-image.json`), the Autopsy case
notes, and which erase options you used. Addition B's technical report uses them.
