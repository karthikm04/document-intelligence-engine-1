# Label update (Shipping labels tab only; Documents and Forms are not touched)

Changes in services\label-service: extract.py, understand.py, main.py (+ new docx_label.py), requirements.txt (+ python-docx)
Frontend: one file, LabelDetailModal.tsx (adds a "Download Word" button next to "Download JSON")

## Step 1 - back up
cd C:\CS\doc-pipeline-fixed\doc-pipeline
Copy-Item services\label-service\app services\label-service\app_backup2 -Recurse
Copy-Item services\label-service\requirements.txt services\label-service\requirements.txt.bak
Copy-Item frontend\src\components\labels\LabelDetailModal.tsx frontend\src\components\labels\LabelDetailModal.tsx.bak

## Step 2 - copy (unzip to C:\CS\label-update first)
Copy-Item C:\CS\label-update\label-update\services\label-service\app\*.py services\label-service\app\ -Force
Copy-Item C:\CS\label-update\label-update\services\label-service\requirements.txt services\label-service\ -Force
Copy-Item C:\CS\label-update\label-update\frontend\src\components\labels\LabelDetailModal.tsx frontend\src\components\labels\ -Force

## Step 3 - check
Select-String -Path services\label-service\app\docx_label.py -Pattern "def build_label_docx"
Select-String -Path services\label-service\requirements.txt -Pattern "python-docx"

## Step 4 - rebuild only label-service, then check
docker compose -f docker-compose.yml -f docker-compose.forms.yml up -d --build label-service
Invoke-RestMethod http://localhost:8002/health

## Step 5 - old labels keep their old results. To re-read them with the new code, use "re-extract" in the Labels tab (POST /labels/reextract).

## Undo
Remove-Item services\label-service\app -Recurse ; Rename-Item services\label-service\app_backup2 app
Copy the .bak files back, rebuild label-service.
