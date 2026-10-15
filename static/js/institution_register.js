/**
 * institution_register.js
 * ------------------------------------------
 * يتحكم في صفحة تسجيل المؤسسة التعليمية:
 *  1) معاينة صورة البطاقة وصورة المؤسسة قبل الرفع (مع فحص الحجم 5MB).
 *  2) زر "تحديد الموقع على خرائط جوجل" — يحدد الإحداثيات GPS أو يفتح الخريطة.
 *  3) زر "📋 لصق" — يلصق رابط الخريطة من الحافظة ويستخرج lat/lng تلقائياً.
 *  4) أي تغيير يدوي في حقل رابط الخريطة يُحدّث lat/lng فوراً.
 * ------------------------------------------
 */

document.addEventListener('DOMContentLoaded', function () {

  /* ============================================================
     1) معاينة الصور مع فحص الحجم
     ============================================================ */
  function bindPreview(inputId, previewId) {
    var input   = document.getElementById(inputId);
    var preview = document.getElementById(previewId);
    if (!input || !preview) return;

    input.setAttribute('accept', 'image/*');

    input.addEventListener('change', function () {
      var f = input.files && input.files[0];
      if (!f) return;

      if (f.size > 5 * 1024 * 1024) {
        alert('حجم الصورة كبير — الحد الأقصى 5MB');
        input.value = '';
        preview.innerHTML = '';
        return;
      }

      var url = URL.createObjectURL(f);
      preview.innerHTML =
        '<img src="' + url + '" alt="معاينة" class="js-preview-img">';
    });
  }

  // بطاقة المدير الشخصية
  bindPreview('id_id_image', 'idPreview');
  // صورة / شعار المؤسسة
  bindPreview('id_institution_image', 'instPreview');


  /* ============================================================
     2) مرجعيات DOM — حقول الخريطة
     ============================================================ */
  var latInput        = document.getElementById('id_latitude');
  var lngInput        = document.getElementById('id_longitude');
  var mapsLinkInput   = document.getElementById('id_maps_link');
  var cityInput       = document.getElementById('id_city');
  var btnOpenMaps     = document.getElementById('btnOpenAndPinMaps');
  var mapsBtnIcon     = document.getElementById('mapsBtnIcon');
  var mapsBtnText     = document.getElementById('mapsBtnText');
  var mapsStatusMsg   = document.getElementById('mapsStatusMsg');
  var btnPasteAction  = document.getElementById('btnPasteAction');


  /* ============================================================
     3) دالة — استخراج lat/lng من نص / رابط
     ============================================================ */
  function parseCoords(text) {
    if (!text) return null;
    text = text.trim();

    var patterns = [
      /@(-?\d+\.\d{3,}),(-?\d+\.\d{3,})/,
      /q=(-?\d+\.\d{3,}),(-?\d+\.\d{3,})/,
      /place\/[^/]+\/@(-?\d+\.\d{3,}),(-?\d+\.\d{3,})/,
      /(-?\d+\.\d{3,})[,\s/]+(-?\d+\.\d{3,})/,
    ];

    for (var i = 0; i < patterns.length; i++) {
      var m = text.match(patterns[i]);
      if (m && m[1] && m[2]) {
        var lat = parseFloat(m[1]);
        var lng = parseFloat(m[2]);
        if (!isNaN(lat) && !isNaN(lng) &&
            lat >= -90 && lat <= 90 &&
            lng >= -180 && lng <= 180) {
          return { lat: lat, lng: lng };
        }
      }
    }
    return null;
  }


  /* ============================================================
     4) دالة — تطبيق رابط الخريطة + lat/lng في حقول النموذج
     ============================================================ */
  function applyLocation(url, msg) {
    if (!url) return;
    if (mapsLinkInput) mapsLinkInput.value = url;

    var coords = parseCoords(url);
    if (coords) {
      if (latInput) latInput.value = coords.lat.toFixed(6);
      if (lngInput) lngInput.value = coords.lng.toFixed(6);
    }

    if (mapsStatusMsg) {
      mapsStatusMsg.classList.remove('is-hidden');
      mapsStatusMsg.classList.add('is-success');
      mapsStatusMsg.textContent = '✅ ' + (msg || 'تم تثبيت رابط الموقع!');
    }
    refreshMapsBtn();
  }


  /* ============================================================
     زر ذكي: فارغ = لصق من الحافظة / فيه نص = نسخ إلى الحافظة
     ============================================================ */
  function refreshMapsBtn() {
    if (!btnPasteAction) return;
    var hasText = !!(mapsLinkInput && mapsLinkInput.value.trim());
    var ico = btnPasteAction.querySelector('.paste-ico');
    var txt = btnPasteAction.querySelector('.paste-txt');
    btnPasteAction.classList.toggle('is-copy', hasText);
    btnPasteAction.classList.toggle('is-paste', !hasText);
    btnPasteAction.title = hasText ? 'نسخ الرابط إلى الحافظة' : 'لصق الرابط من الحافظة';
    if (ico) ico.textContent = hasText ? '⧉' : '📋';
    if (txt) txt.textContent = hasText ? 'نسخ' : 'لصق';
  }

  function copyMapsLink() {
    var val = mapsLinkInput.value.trim();
    function done() { applyLocation(val, 'تم نسخ رابط الموقع ✅'); }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(val).then(done).catch(function () {
        mapsLinkInput.select();
        try { document.execCommand('copy'); done(); } catch (e) { /* تجاهل */ }
      });
    } else {
      mapsLinkInput.select();
      try { document.execCommand('copy'); done(); } catch (e) { /* تجاهل */ }
    }
  }


  /* ============================================================
     5) زر "تحديد الموقع على خرائط جوجل"
     ============================================================ */
  if (btnOpenMaps) {
    btnOpenMaps.addEventListener('click', function () {
      if (mapsBtnIcon) mapsBtnIcon.textContent = '⏳';
      if (mapsBtnText) mapsBtnText.textContent = 'جاري تحديد موقعك...';

      if (navigator.geolocation) {
        navigator.geolocation.getCurrentPosition(
          // ✅ نجح — حصلنا على الإحداثيات
          function (pos) {
            var lat = pos.coords.latitude.toFixed(6);
            var lng = pos.coords.longitude.toFixed(6);
            var url = 'https://www.google.com/maps?q=' + lat + ',' + lng;
            applyLocation(url, 'تم تثبيت الموقع! فُتحت الخريطة لتأكيده أو تعديله.');
            window.open(url, '_blank');
            if (mapsBtnIcon) mapsBtnIcon.textContent = '🗺️';
            if (mapsBtnText) mapsBtnText.textContent = 'تحديد موقع المؤسسة على خرائط جوجل';
          },
          // ❌ رُفض أو فشل
          function () {
            var city        = (cityInput && cityInput.value.trim()) || 'صنعاء';
            var fallbackUrl = 'https://www.google.com/maps/search/' + encodeURIComponent(city);
            window.open(fallbackUrl, '_blank');
            if (mapsBtnIcon) mapsBtnIcon.textContent = '🗺️';
            if (mapsBtnText) mapsBtnText.textContent = 'تحديد موقع المؤسسة على خرائط جوجل';
            if (mapsStatusMsg) {
              mapsStatusMsg.classList.remove('is-hidden');
              mapsStatusMsg.classList.remove('is-success');
              mapsStatusMsg.classList.add('is-info');
              mapsStatusMsg.innerHTML =
                'ℹ️ حدد موقع المؤسسة في الخريطة، ثم اضغط <b>(مشاركة / نسخ الرابط)</b>' +
                ' واضغط زر <b>(📋 لصق)</b> هنا.';
            }
          },
          { enableHighAccuracy: true, timeout: 8000, maximumAge: 0 }
        );
      } else {
        window.open('https://maps.google.com', '_blank');
        if (mapsBtnIcon) mapsBtnIcon.textContent = '🗺️';
        if (mapsBtnText) mapsBtnText.textContent = 'تحديد موقع المؤسسة على خرائط جوجل';
      }
    });
  }


  /* ============================================================
     6) الزر الذكي — نسخ إن وُجد نص، لصق إن كان فارغاً
     ============================================================ */
  if (btnPasteAction) {
    btnPasteAction.addEventListener('click', function () {
      var hasText = !!(mapsLinkInput && mapsLinkInput.value.trim());
      if (hasText) {
        copyMapsLink();
        return;
      }
      if (navigator.clipboard && navigator.clipboard.readText) {
        navigator.clipboard.readText()
          .then(function (clip) {
            if (clip && clip.trim()) {
              applyLocation(clip.trim(), 'تم لصق الرابط بنجاح!');
            } else {
              alert('الحافظة فارغة — انسخ رابط الموقع من تطبيق الخرائط أولاً.');
            }
          })
          .catch(function () {
            if (mapsLinkInput) mapsLinkInput.focus();
          });
      } else {
        if (mapsLinkInput) mapsLinkInput.focus();
      }
    });
  }


  /* ============================================================
     7) الكتابة / اللصق اليدوي في حقل الرابط
     ============================================================ */
  if (mapsLinkInput) {
    mapsLinkInput.addEventListener('input', function () {
      var val = mapsLinkInput.value.trim();
      if (val) applyLocation(val, 'تم التعرف على الرابط!');
      refreshMapsBtn();
    });
  }

  refreshMapsBtn();

}); // end DOMContentLoaded
