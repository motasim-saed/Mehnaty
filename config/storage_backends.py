import os
import uuid
from botocore.exceptions import ClientError
from storages.backends.s3 import S3Storage


class SupabaseMediaStorage(S3Storage):
    """
    مخزن سحابي مخصص لـ Supabase Storage (S3):
    1. يقوم بتوليد اسم إنجليزي فريد (UUID) لكل ملف يتم رفعه، مما يمنع نهائياً مشاكل الحروف العربية
       أو الرموز الخاصة التي تسبب خطأ (400 Bad Request) في S3.
    2. يعالج أخطاء فحص الملفات (HeadObject) بأمان تام في حال كان الملف غير موجود.
    """

    def get_available_name(self, name, max_length=None):
        dir_name, file_name = os.path.split(name)
        _, file_ext = os.path.splitext(file_name)
        # اسم إنجليزي عشوائي فريد لمنع التعارض والحروف غير المتوافقة
        clean_ext = file_ext.lower() if file_ext else ".jpg"
        unique_name = f"{uuid.uuid4().hex[:16]}{clean_ext}"
        safe_path = os.path.join(dir_name, unique_name).replace("\\", "/")
        return super().get_available_name(safe_path, max_length=max_length)

    def exists(self, name):
        try:
            return super().exists(name)
        except ClientError as err:
            error_code = str(err.response.get("Error", {}).get("Code", ""))
            # سوبابيس وكلاود فلير قد يعيدان 404 أو 400 عند فحص ملف غير موجود
            if error_code in ["404", "400", "NoSuchKey", "NotFound"]:
                return False
            return False
        except Exception:
            return False
