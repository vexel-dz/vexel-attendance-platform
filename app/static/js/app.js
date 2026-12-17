(function () {
  // Barcode / badge scanner as keyboard wedge: on Enter, select the matching employee.
  document.querySelectorAll('[data-barcode-input]').forEach(function (input) {
    input.addEventListener('keydown', function (event) {
      if (event.key !== 'Enter') return;
      event.preventDefault();
      var code = input.value.trim().toUpperCase();
      var select = document.getElementById(input.dataset.target);
      if (select && code) {
        for (var i = 0; i < select.options.length; i++) {
          var option = select.options[i];
          if (option.value && option.text.toUpperCase().indexOf(code) !== -1) {
            select.selectedIndex = i;
            break;
          }
        }
      }
      input.value = '';
      input.focus();
    });
    input.focus();
  });

  // Universal reader capture on the kiosk: buffer keystrokes from ANY
  // keyboard-emulating reader (badge, RFID, fingerprint HID, foot pedal...)
  // even when the code input is not focused, and submit on Enter.
  var kioskCode = document.getElementById('kiosk-code');
  var kioskForm = document.getElementById('kiosk-form');
  if (kioskCode && kioskForm) {
    var buffer = '';
    var lastKey = 0;
    document.addEventListener('keydown', function (event) {
      if (document.activeElement === kioskCode) return; // normal typing in the field
      if (event.key === 'Enter') {
        if (buffer.length >= 2) {
          kioskCode.value = buffer;
          kioskForm.submit();
        }
        buffer = '';
        return;
      }
      var now = Date.now();
      if (now - lastKey > 1000) buffer = '';
      lastKey = now;
      if (event.key.length === 1) {
        buffer += event.key;
        var fb = document.getElementById('finger-buffer');
        if (fb) fb.textContent = '\u2022'.repeat(buffer.length) || '\u2022';
      }
    });
  }

  // Kiosk camera with QR / barcode detection (Chromium BarcodeDetector API).
  var video = document.getElementById('kiosk-video');
  if (!video) return;
  var status = document.getElementById('camera-status');
  var form = document.getElementById('kiosk-form');
  var codeInput = document.getElementById('kiosk-code');
  if (!('BarcodeDetector' in window) || !navigator.mediaDevices) {
    if (status) status.textContent = 'Camera scanning not supported by this browser - use a USB scanner or type the code.';
    return;
  }
  navigator.mediaDevices
    .getUserMedia({ video: { facingMode: 'environment' } })
    .then(function (stream) {
      video.srcObject = stream;
      video.play();
      if (status) status.textContent = '';
      var detector = new window.BarcodeDetector({ formats: ['qr_code', 'code_128', 'code_39', 'ean_13'] });
      var last = '';
      var lastAt = 0;
      function tick() {
        if (video.readyState >= 2) {
          detector
            .detect(video)
            .then(function (codes) {
              if (codes.length) {
                var value = codes[0].rawValue || '';
                var now = Date.now();
                if (value && (value !== last || now - lastAt > 4000)) {
                  last = value;
                  lastAt = now;
                  codeInput.value = value;
                  form.submit();
                  return;
                }
              }
              setTimeout(tick, 350);
            })
            .catch(function () {
              setTimeout(tick, 800);
            });
        } else {
          setTimeout(tick, 300);
        }
      }
      tick();
    })
    .catch(function () {
      if (status) status.textContent = 'Camera unavailable (needs HTTPS and permission).';
    });
})();

// Guided face scan (banking style): multi-frame capture sent to the server.
(function () {
  var video = document.getElementById('face-admin-video');
  var button = document.getElementById('face-admin-capture');
  if (!video || !button || !navigator.mediaDevices) return;
  var status = document.getElementById('face-admin-status');
  var canvas = document.createElement('canvas');
  var busy = false;
  navigator.mediaDevices
    .getUserMedia({ video: true })
    .then(function (stream) { video.srcObject = stream; video.play(); })
    .catch(function () {});
  button.addEventListener('click', function () {
    if (busy || video.readyState < 2) return;
    busy = true;
    video.classList.add('scanning');
    if (status) status.textContent = button.dataset.msgScanning || '';
    var frames = [];
    var timer = setInterval(function () {
      canvas.width = video.videoWidth;
      canvas.height = video.videoHeight;
      canvas.getContext('2d').drawImage(video, 0, 0);
      frames.push(canvas.toDataURL('image/jpeg', 0.75));
      if (frames.length < 5) return;
      clearInterval(timer);
      fetch('/admin/face/scan', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ images: frames }),
      })
        .then(function (r) { return r.json().then(function (d) { return { ok: r.ok, d: d }; }); })
        .then(function (res) {
          video.classList.remove('scanning');
          busy = false;
          if (status) status.textContent = res.ok ? button.dataset.msgOk || '' : button.dataset.msgFailed || '';
          var form = document.getElementById('face-admin-form');
          if (res.ok && form) form.submit();
        })
        .catch(function () {
          video.classList.remove('scanning');
          busy = false;
          if (status) status.textContent = button.dataset.msgFailed || '';
        });
    }, 450);
  });
})();

// Camera switcher (selfie / rear) for [data-camera] buttons.
(function () {
  function start(video, facing) {
    if (video.srcObject) {
      video.srcObject.getTracks().forEach(function (track) { track.stop(); });
    }
    if (!navigator.mediaDevices) return;
    navigator.mediaDevices
      .getUserMedia({ video: { facingMode: facing } })
      .then(function (stream) { video.srcObject = stream; video.play(); })
      .catch(function () {});
  }
  document.querySelectorAll('[data-camera]').forEach(function (button) {
    button.addEventListener('click', function (event) {
      event.preventDefault();
      var video = document.getElementById(button.dataset.video || 'kiosk-video');
      if (video) start(video, button.dataset.camera);
    });
  });
})();
