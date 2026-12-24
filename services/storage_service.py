"""Attachment vault storage abstraction (Local Vault + optional S3 pre-signed URLs)."""

import os
from flask import send_from_directory, redirect
from werkzeug.utils import secure_filename


class LocalVaultStorage:
    """Stores attachments outside static/ in UPLOAD_FOLDER and enforces safe download headers."""

    def __init__(self, upload_folder):
        self.upload_folder = os.path.abspath(upload_folder)
        os.makedirs(self.upload_folder, exist_ok=True)

    def save_local_file(self, src_path, stored_filename):
        # Local files are already written directly inside upload_folder after validation
        return stored_filename

    def send_download(self, stored_filename, original_filename, content_type, fallback_folder=None):
        safe_name = os.path.basename(stored_filename)
        target_abs = os.path.abspath(os.path.join(self.upload_folder, safe_name))
        directory = self.upload_folder

        if not target_abs.startswith(self.upload_folder + os.sep):
            return None

        if not os.path.isfile(target_abs):
            if fallback_folder:
                legacy_dir = os.path.abspath(fallback_folder)
                legacy_abs = os.path.abspath(os.path.join(legacy_dir, safe_name))
                if legacy_abs.startswith(legacy_dir + os.sep) and os.path.isfile(legacy_abs):
                    directory = legacy_dir
                else:
                    return None
            else:
                return None

        response = send_from_directory(
            directory=directory,
            path=safe_name,
            as_attachment=True,
            download_name=original_filename,
            mimetype=content_type,
        )
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Download-Options'] = 'noopen'
        return response


class S3VaultStorage:
    """Private S3 bucket vault that serves downloads via short-lived pre-signed URLs."""

    def __init__(self, bucket, region='us-east-1', presign_expiry=300):
        self.bucket = bucket
        self.region = region
        self.presign_expiry = presign_expiry

    def _client(self):
        import boto3
        return boto3.client('s3', region_name=self.region)

    def save_local_file(self, src_path, stored_filename):
        client = self._client()
        client.upload_file(
            src_path,
            self.bucket,
            stored_filename,
            ExtraArgs={'ServerSideEncryption': 'AES256'},
        )
        try:
            os.remove(src_path)
        except OSError:
            pass
        return stored_filename

    def send_download(self, stored_filename, original_filename, content_type, fallback_folder=None):
        client = self._client()
        safe_download_name = secure_filename(original_filename or '') or 'attachment'
        url = client.generate_presigned_url(
            'get_object',
            Params={
                'Bucket': self.bucket,
                'Key': stored_filename,
                'ResponseContentDisposition': f'attachment; filename="{safe_download_name}"',
                'ResponseContentType': content_type or 'application/octet-stream',
            },
            ExpiresIn=self.presign_expiry,
        )
        return redirect(url)


def get_vault_storage(app_config):
    """Return configured vault storage backend."""
    backend = app_config.get('STORAGE_BACKEND', 'local')
    if backend == 's3' and app_config.get('S3_BUCKET'):
        return S3VaultStorage(
            bucket=app_config['S3_BUCKET'],
            region=app_config.get('S3_REGION', 'us-east-1'),
            presign_expiry=app_config.get('S3_PRESIGN_EXPIRY', 300),
        )
    return LocalVaultStorage(app_config['UPLOAD_FOLDER'])
