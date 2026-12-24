/**
 * shop_register.js — منطق تسجيل صاحب المحل.
 * مستخرج من templates/accounts/register_shop.html
 * 1) معاينة الصور 2) خرائط جوجل 3) لصق الرابط
 */
document.addEventListener('DOMContentLoaded', function () {
  function bindPreview(inputId, previewId) {
    var input = document.getElementById(inputId);
    var preview = document.getElementById(previewId);
    if (input && preview) {
      input.setAttribute('accept', 'image/*');
      input.addEventListener('change', function () {
        var f = input.files && input.files[0];
        if (!f) return;
        if (f.size > 5 * 1024 * 1024) {
          alert('حجم الصورة كبير — الحد الأقصى 5MB');
          input.value = '';
          return;
        }
        var url = URL.createObjectURL(f);
        preview.innerHTML = '<img class="js-preview-img" src="' + url + '" alt="معاينة">';
      });
    }
  }
  bindPreview('id_id_image', 'idPreview');
  bindPreview('id_shop_image', 'shopPreview');

  var latInput = document.getElementById('id_latitude');
  var lngInput = document.getElementById('id_longitude');
  var mapsLinkInput = document.getElementById('id_maps_link');
  var cityInput = document.getElementById('id_city');
  var btnOpenAndPinMaps = document.getElementById('btnOpenAndPinMaps');
  var mapsBtnIcon = document.getElementById('mapsBtnIcon');
  var mapsBtnText = document.getElementById('mapsBtnText');
  var mapsStatusMsg = document.getElementById('mapsStatusMsg');
  var btnPasteAction = document.getElementById('btnPasteAction');

  function parseCoordinatesFromText(text) {
    if (!text) return null;
    text = text.trim();
    var patterns = [
      /@(-?\d+\.\d{3,}),(-?\d+\.\d{3,})/,
      /q=(-?\d+\.\d{3,}),(-?\d+\.\d{3,})/,
      /place\/[^\/]+\/@(-?\d+\.\d{3,}),(-?\d+\.\d{3,})/,
      /(-?\d+\.\d{3,})[,\s/]+(-?\d+\.\d{3,})/
    ];
    for (var i = 0; i < patterns.length; i++) {
      var match = text.match(patterns[i]);
      if (match && match[1] && match[2]) {
        var lat = parseFloat(match[1]);
        var lng = parseFloat(match[2]);
        if (!isNaN(lat) && !isNaN(lng) && lat >= -90 && lat <= 90 && lng >= -180 && lng <= 180) {
          return { lat: lat, lng: lng };
        }
      }
    }
    return null;
  }

  function showStatus(msg, kind) {
    if (!mapsStatusMsg) return;
    mapsStatusMsg.classList.remove('is-hidden');
    mapsStatusMsg.classList.toggle('is-success', kind === 'success');
    mapsStatusMsg.classList.toggle('is-info', kind === 'info');
    mapsStatusMsg.textContent = '' + msg;
  }

  function applyLocationValue(url, feedbackMsg) {
    if (!url) return;
    if (mapsLinkInput) mapsLinkInput.value = url;
    var coords = parseCoordinatesFromText(url);
    if (coords) {
      if (latInput) latInput.value = coords.lat.toFixed(6);
      if (lngInput) lngInput.value = coords.lng.toFixed(6);
    }
    showStatus(feedbackMsg || 'تم تثبيت رابط الموقع بنجاح!', 'success');
    refreshMapsBtn();
  }

  if (btnOpenAndPinMaps) {
    btnOpenAndPinMaps.addEventListener('click', function () {
      mapsBtnIcon.textContent = '⏳';
      mapsBtnText.textContent = 'جاري فتح الخرائط وتثبيت موقعك...';

      if (navigator.geolocation) {
        navigator.geolocation.getCurrentPosition(
          function (pos) {
            var lat = pos.coords.latitude.toFixed(6);
            var lng = pos.coords.longitude.toFixed(6);
            var gmapsUrl = 'https://www.google.com/maps?q='+ lat +','+ lng;
            applyLocationValue(gmapsUrl, 'تم تثبيت الرابط');
            var map = document.getElementById('shopMapPreview');
            if (map) {
              map.src = 'https://maps.google.com/maps?q=' + pos.coords.latitude + ',' + pos.coords.longitude + '&z=16&output=embed';
              map.style.display = 'block';
            }
            window.open(gmapsUrl, '_blank', 'noopener');
            mapsBtnIcon.textContent = '';
            mapsBtnText.textContent = 'تحديد الموقع';
          },
          function (err) {
            var map = document.getElementById('shopMapPreview');
            if (map) map.style.display = 'none';
            var msg = 'تعذر تحديد موقعك. الصق رابط الخرائط في الحقل أدناه.';
            if (err && err.code === 1) msg = 'المتصفح رفض إذن الموقع. اسمح بالوصول من إعدادات المتصفح، أو الصق رابط الخرائط يدوياً.';
            else if (err && err.code === 3) msg = 'انتهت مهلة تحديد الموقع. جرّب مرة ثانية أو الصق رابط الخرائط يدوياً.';
            if (mapsStatusMsg) {
              mapsStatusMsg.classList.remove('is-hidden', 'is-success');
              mapsStatusMsg.classList.add('is-info');
              mapsStatusMsg.textContent = msg;
            }
            mapsBtnIcon.textContent = '';
            mapsBtnText.textContent = 'تحديد الموقع';
            if (btnOpenAndPinMaps) btnOpenAndPinMaps.disabled = false;
          },
          { enableHighAccuracy: true, timeout: 15000, maximumAge: 0 }
        );
      } else {
        mapsBtnIcon.textContent = '';
        mapsBtnText.textContent = 'تحديد الموقع';
        showStatus('متصفحك لا يدعم خاصية تحديد الموقع. الصق رابط الخرائط في الحقل أدناه.', 'info');
      }
    });
  }

  /* زر ذكي: فارغ = لصق من الحافظة / فيه نص = نسخ إلى الحافظة */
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

  function copyMapsLink() {
    var val = mapsLinkInput.value.trim();
    function done() { showStatus('تم نسخ رابط الموقع', 'success'); }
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

  if (btnPasteAction) {
    btnPasteAction.addEventListener('click', function () {
      var hasText = !!(mapsLinkInput && mapsLinkInput.value.trim());
      if (hasText) {
        copyMapsLink();
        return;
      }
      if (navigator.clipboard && navigator.clipboard.readText) {
        navigator.clipboard.readText().then(function (clipText) {
          if (clipText && clipText.trim()) {
            applyLocationValue(clipText.trim(), 'تم لصق الرابط بنجاح!');
          } else {
            alert('الحافظة فارغة — انسخ رابط الموقع من تطبيق الخرائط أولاً.');
          }
        }).catch(function () {
          if (mapsLinkInput) mapsLinkInput.focus();
        });
      } else {
        if (mapsLinkInput) mapsLinkInput.focus();
      }
    });
  }

  if (mapsLinkInput) {
    mapsLinkInput.addEventListener('input', function () {
      applyLocationValue(mapsLinkInput.value.trim(), 'تم التعرف على الرابط الملصق!');
      refreshMapsBtn();
    });
  }
  refreshMapsBtn();
});
