document.addEventListener('DOMContentLoaded', function () {

  /* ============================================================
     1) معاينة الصور مع فحص الحجم (مطابق للـ IDs في HTML لديك)
     ============================================================ */
  function bindPreview(inputId, previewId) {
    var input = document.getElementById(inputId);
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
      preview.innerHTML = '<img src="' + url + '" alt="معاينة" class="js-preview-img" style="max-width:100px; max-height:100px; display:block; margin-top:5px;">';
    });
  }

  // ربط معاينة البطاقة وصورة المحل بالأسماء الصحيحة
  bindPreview('id_id_image', 'idPreview');
  bindPreview('id_shop_image', 'shopPreview');


  /* ============================================================
     2) مرجعيات DOM — حقول الخريطة
     ============================================================ */
  var latInput = document.getElementById('id_latitude');
  var lngInput = document.getElementById('id_longitude');
  var mapsLinkInput = document.getElementById('id_maps_link');
  var cityInput = document.getElementById('id_city');
  var btnOpenMaps = document.getElementById('btnOpenAndPinMaps');
  var mapsBtnIcon = document.getElementById('mapsBtnIcon');
  var mapsBtnText = document.getElementById('mapsBtnText');
  var mapsStatusMsg = document.getElementById('mapsStatusMsg');
  var btnPasteAction = document.getElementById('btnPasteAction');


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
        if (!isNaN(lat) && !isNaN(lng) && lat >= -90 && lat <= 90 && lng >= -180 && lng <= 180) {
          return { lat: lat, lng: lng };
        }
      }
    }
    return null;
  }


  /* ============================================================
     4) دالة — تطبيق رابط الخريطة + lat/lng وإظهار الرسالة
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
      mapsStatusMsg.classList.remove('is-hidden', 'is-danger', 'is-info');
      mapsStatusMsg.classList.add('is-success');
      mapsStatusMsg.innerHTML = msg || 'تم تثبيت رابط الموقع بنجاح!';
    }
    refreshMapsBtn();
  }


  function refreshMapsBtn() {
    if (!btnPasteAction) return;
    var hasText = !!(mapsLinkInput && mapsLinkInput.value.trim());
    var ico = btnPasteAction.querySelector('.paste-ico');
    var txt = btnPasteAction.querySelector('.paste-txt');
    btnPasteAction.classList.toggle('is-copy', hasText);
    btnPasteAction.classList.toggle('is-paste', !hasText);
    btnPasteAction.title = hasText ? 'نسخ الرابط إلى الحافظة' : 'لصق الرابط من الحافظة';
    if (ico) ico.textContent = hasText ? '⧉' : '';
    if (txt) txt.textContent = hasText ? 'نسخ' : 'لصق';
  }


  /* ============================================================
     5) زر "تحديد الموقع" مع إظهار رسالة طلب الإذن للمستخدم
     ============================================================ */
  if (btnOpenMaps) {
    btnOpenMaps.addEventListener('click', function () {
      if (mapsBtnIcon) mapsBtnIcon.textContent = '⏳';
      if (mapsBtnText) mapsBtnText.textContent = 'جاري تحديد موقعك...';

      // إظهار رسالة إرشادية للمستخدم يطلب فيها السماح بالمتصفح
      if (mapsStatusMsg) {
        mapsStatusMsg.classList.remove('is-hidden', 'is-success', 'is-danger');
        mapsStatusMsg.classList.add('is-info');
        mapsStatusMsg.innerHTML = '📍 <b>تنبيه:</b> سيسألك المتصفح الآن منح الإذن لتحديد موقعك. الرجاء الضغط على <b>(السماح / Allow)</b>.';
      }

      if (navigator.geolocation) {
        navigator.geolocation.getCurrentPosition(
          function (pos) {
            var lat = pos.coords.latitude.toFixed(6);
            var lng = pos.coords.longitude.toFixed(6);
            var url = 'https://www.google.com/maps?q=' + lat + ',' + lng;
            applyLocation(url, '✅ تم تثبيت موقعك!');
            var map = document.getElementById('institutionMapPreview');
            if (map) {
              map.src = 'https://maps.google.com/maps?q=' + pos.coords.latitude + ',' + pos.coords.longitude + '&z=16&output=embed';
              map.style.display = 'block';
            }
            window.open(url, '_blank', 'noopener');
            if (mapsBtnIcon) mapsBtnIcon.textContent = '';
            if (mapsBtnText) mapsBtnText.textContent = 'تحديد الموقع';
          },
          function (err) {
            var map = document.getElementById('institutionMapPreview');
            if (map) map.style.display = 'none';
            var msg = 'تعذر تحديد موقعك. الصق رابط الخرائط في الحقل أدناه.';
            if (err && err.code === 1) msg = 'المتصفح رفض إذن الموقع. اسمح بالوصول من إعدادات المتصفح، أو الصق رابط الخرائط يدوياً.';
            else if (err && err.code === 3) msg = 'انتهت مهلة تحديد الموقع. جرّب مرة ثانية أو الصق رابط الخرائط يدوياً.';

            if (mapsBtnIcon) mapsBtnIcon.textContent = '';
            if (mapsBtnText) mapsBtnText.textContent = 'تحديد الموقع';

            if (mapsStatusMsg) {
              mapsStatusMsg.classList.remove('is-hidden', 'is-success', 'is-info');
              mapsStatusMsg.classList.add('is-danger');
              mapsStatusMsg.textContent = msg;
            }
          },
          { enableHighAccuracy: true, timeout: 15000, maximumAge: 0 }
        );
      } else {
        if (mapsBtnIcon) mapsBtnIcon.textContent = '';
        if (mapsBtnText) mapsBtnText.textContent = 'تحديد الموقع';
        if (mapsStatusMsg) {
          mapsStatusMsg.classList.remove('is-hidden', 'is-success', 'is-info');
          mapsStatusMsg.classList.add('is-danger');
          mapsStatusMsg.textContent = '⚠️ متصفحك لا يدعم خاصية تحديد الموقع الجغرافي.';
        }
      }
    });
  }


  /* ============================================================
     6) الزر الذكي (لصق / نسخ)
     ============================================================ */
  if (btnPasteAction) {
    btnPasteAction.addEventListener('click', function () {
      var hasText = !!(mapsLinkInput && mapsLinkInput.value.trim());
      if (hasText) {
        var val = mapsLinkInput.value.trim();
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(val).then(function() {
            applyLocation(val, 'تم نسخ رابط الموقع بنجاح!');
          });
        }
        return;
      }
      if (navigator.clipboard && navigator.clipboard.readText) {
        navigator.clipboard.readText().then(function (clip) {
          if (clip && clip.trim()) {
            applyLocation(clip.trim(), 'تم لصق الرابط واستخراج الإحداثيات بنجاح!');
          } else {
            alert('الحافظة فارغة — انسخ رابط الموقع من خرائط جوجل أولاً.');
          }
        }).catch(function () {
          if (mapsLinkInput) mapsLinkInput.focus();
        });
      }
    });
  }


  /* ============================================================
     7) الكتابة اليدوية في حقل الرابط
     ============================================================ */
  if (mapsLinkInput) {
    mapsLinkInput.addEventListener('input', function () {
      var val = mapsLinkInput.value.trim();
      if (val) {
        applyLocation(val, 'تم التعرف على الرابط وتحديث الإحداثيات!');
      }
      refreshMapsBtn();
    });
  }

  refreshMapsBtn();

});