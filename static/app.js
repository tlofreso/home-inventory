(() => {
  'use strict';

  // --- Toast feedback ---
  let toastTimer = null;
  function showToast(message) {
    const el = document.getElementById('appToast');
    if (!el) return;
    el.textContent = message;
    el.classList.add('visible');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove('visible'), 1900);
  }

  // --- One-tap copy buttons ([data-copy]) ---
  document.addEventListener('click', (e) => {
    const btn = e.target.closest('[data-copy]');
    if (!btn) return;
    e.preventDefault();
    e.stopPropagation();

    const text = btn.getAttribute('data-copy');
    const label = btn.getAttribute('data-copy-label') || 'Value';
    if (!text) return;

    const done = () => showToast(`Copied ${label}`);
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done).catch(() => fallbackCopy(text, done));
    } else {
      fallbackCopy(text, done);
    }
  });

  function fallbackCopy(text, cb) {
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.style.position = 'fixed';
    ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.select();
    try {
      document.execCommand('copy');
      cb();
    } finally {
      document.body.removeChild(ta);
    }
  }

  // --- Clickable cards & table rows ---
  document.addEventListener('click', (e) => {
    const target = e.target.closest('[data-href]');
    if (!target) return;
    if (e.target.closest('a, button, form, input, select, textarea, label, [data-copy]')) return;
    const sel = window.getSelection ? window.getSelection().toString() : '';
    if (sel) return;
    const href = target.getAttribute('data-href');
    if (!href) return;
    if (e.metaKey || e.ctrlKey) {
      window.open(href, '_blank', 'noopener');
    } else {
      window.location.href = href;
    }
  });

  document.addEventListener('auxclick', (e) => {
    if (e.button !== 1) return;
    const target = e.target.closest('[data-href]');
    if (!target) return;
    if (e.target.closest('a, button, form, input, select')) return;
    const href = target.getAttribute('data-href');
    if (href) window.open(href, '_blank', 'noopener');
  });

  // --- Dismiss flash alerts ---
  document.addEventListener('click', (e) => {
    const closeBtn = e.target.closest('.flash-close');
    if (closeBtn) {
      const flash = closeBtn.closest('.flash');
      if (flash) flash.remove();
    }
  });

  // --- Inventory Search, Filter, Sort & View Toggle ---
  const inventoryRoot = document.getElementById('inventoryRoot');
  if (inventoryRoot) {
    const searchInput = document.getElementById('inventorySearch');
    const clearBtn = document.getElementById('searchClear');
    const roomSelect = document.getElementById('roomFilter');
    const categorySelect = document.getElementById('categoryFilter');
    const sortSelect = document.getElementById('sortSelect');
    const chips = Array.from(document.querySelectorAll('[data-filter-chip]'));
    const statCards = Array.from(document.querySelectorAll('[data-stat-filter]'));
    const viewButtons = Array.from(document.querySelectorAll('[data-view-btn]'));
    const resultsText = document.getElementById('resultsCount');
    const resetBtn = document.getElementById('resetFiltersBtn');
    const emptyFilterState = document.getElementById('emptyFilterState');
    const cardsContainer = document.getElementById('itemsCards');
    const tableBody = document.getElementById('itemsTableBody');

    let activeQuickFilter = 'all';

    // View mode persistence (desktop defaults to table; phones always show cards via CSS)
    const savedMode = localStorage.getItem('hi_view_mode') || 'table';
    function setViewMode(mode) {
      inventoryRoot.setAttribute('data-view-mode', mode);
      viewButtons.forEach((btn) => {
        btn.classList.toggle('active', btn.getAttribute('data-view-btn') === mode);
      });
      try {
        localStorage.setItem('hi_view_mode', mode);
      } catch (_) {}
    }
    setViewMode(savedMode);

    viewButtons.forEach((btn) => {
      btn.addEventListener('click', () => setViewMode(btn.getAttribute('data-view-btn')));
    });

    function syncQuickUI() {
      chips.forEach((c) => {
        c.classList.toggle('active', c.getAttribute('data-filter-chip') === activeQuickFilter);
      });
      statCards.forEach((s) => {
        const f = s.getAttribute('data-stat-filter');
        s.classList.toggle('is-active', f !== 'all' && f === activeQuickFilter);
      });
    }

    function applyFilters() {
      const q = (searchInput?.value || '').trim().toLowerCase();
      const room = roomSelect?.value || '';
      const category = categorySelect?.value || '';
      const sortBy = sortSelect?.value || 'name_asc';

      if (clearBtn) {
        clearBtn.classList.toggle('visible', q.length > 0);
      }

      const cardNodes = cardsContainer ? Array.from(cardsContainer.children) : [];
      const rowNodes = tableBody ? Array.from(tableBody.children) : [];

      const matches = (el) => {
        if (q && !(el.dataset.search || '').includes(q)) return false;
        if (room && (el.dataset.room || '') !== room) return false;
        if (category && (el.dataset.category || '') !== category) return false;
        if (activeQuickFilter === 'warranty_active') {
          if (!['active', 'expiring'].includes(el.dataset.warranty || '')) return false;
        } else if (activeQuickFilter === 'warranty_expiring') {
          if (el.dataset.warranty !== 'expiring') return false;
        } else if (activeQuickFilter === 'warranty_expired') {
          if (el.dataset.warranty !== 'expired') return false;
        } else if (activeQuickFilter === 'has_files') {
          if (Number(el.dataset.files || 0) === 0) return false;
        }
        return true;
      };

      const comparator = (a, b) => {
        switch (sortBy) {
          case 'newest':
            return (b.dataset.created || '').localeCompare(a.dataset.created || '');
          case 'purchase_desc':
            return (b.dataset.purchase || '0000-00-00').localeCompare(a.dataset.purchase || '0000-00-00');
          case 'price_desc':
            return Number(b.dataset.price || -1) - Number(a.dataset.price || -1);
          case 'warranty_asc':
            return (a.dataset.warrantyDate || '9999-12-31').localeCompare(b.dataset.warrantyDate || '9999-12-31');
          case 'name_asc':
          default:
            return (a.dataset.name || '').localeCompare(b.dataset.name || '');
        }
      };

      let visibleCount = 0;
      let visibleValue = 0;

      cardNodes.sort(comparator).forEach((card) => {
        const ok = matches(card);
        card.style.display = ok ? '' : 'none';
        cardsContainer.appendChild(card);
        if (ok) {
          visibleCount += 1;
          const p = Number(card.dataset.price || 0);
          if (p > 0) visibleValue += p;
        }
      });

      rowNodes.sort(comparator).forEach((row) => {
        const ok = matches(row);
        row.style.display = ok ? '' : 'none';
        tableBody.appendChild(row);
      });

      const hasFilters = Boolean(q || room || category || activeQuickFilter !== 'all');
      if (resultsText) {
        const total = cardNodes.length;
        const noun = visibleCount === 1 ? 'item' : 'items';
        const valueStr = visibleValue > 0
          ? ` · $${visibleValue.toLocaleString(undefined, { maximumFractionDigits: 2 })}`
          : '';
        resultsText.textContent = hasFilters
          ? `Showing ${visibleCount} of ${total} ${noun}${valueStr}`
          : `${total} ${total === 1 ? 'item' : 'items'}${valueStr}`;
      }
      if (resetBtn) {
        resetBtn.style.display = hasFilters ? '' : 'none';
      }
      if (emptyFilterState) {
        emptyFilterState.style.display = (cardNodes.length > 0 && visibleCount === 0) ? '' : 'none';
      }
    }

    searchInput?.addEventListener('input', applyFilters);
    clearBtn?.addEventListener('click', () => {
      searchInput.value = '';
      applyFilters();
      searchInput.focus();
    });
    roomSelect?.addEventListener('change', applyFilters);
    categorySelect?.addEventListener('change', applyFilters);
    sortSelect?.addEventListener('change', applyFilters);

    chips.forEach((chip) => {
      chip.addEventListener('click', () => {
        activeQuickFilter = chip.getAttribute('data-filter-chip') || 'all';
        syncQuickUI();
        applyFilters();
      });
    });

    statCards.forEach((card) => {
      card.addEventListener('click', () => {
        const filter = card.getAttribute('data-stat-filter') || 'all';
        activeQuickFilter = (activeQuickFilter === filter && filter !== 'all') ? 'all' : filter;
        syncQuickUI();
        applyFilters();
      });
    });

    resetBtn?.addEventListener('click', () => {
      if (searchInput) searchInput.value = '';
      if (roomSelect) roomSelect.value = '';
      if (categorySelect) categorySelect.value = '';
      activeQuickFilter = 'all';
      syncQuickUI();
      applyFilters();
    });

    // Keyboard shortcut: press "/" to focus search
    document.addEventListener('keydown', (e) => {
      if (e.key === '/' && !['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement?.tagName)) {
        e.preventDefault();
        searchInput?.focus();
      }
    });

    syncQuickUI();
    applyFilters();
  }

  // --- Warranty Quick-Fill (+1 / +2 / +3 / +5 yr) ---
  document.addEventListener('click', (e) => {
    const btn = e.target.closest('[data-warranty-years]');
    if (!btn) return;
    const years = Number(btn.getAttribute('data-warranty-years'));
    const purchaseInput = document.getElementById('purchase_date');
    const warrantyInput = document.getElementById('warranty_expires');
    if (!warrantyInput || !years) return;

    const baseStr = purchaseInput?.value || new Date().toISOString().slice(0, 10);
    const parts = baseStr.split('-').map(Number);
    if (parts.length !== 3) return;
    const d = new Date(Date.UTC(parts[0] + years, parts[1] - 1, parts[2]));
    warrantyInput.value = d.toISOString().slice(0, 10);
    showToast(`Warranty set to ${warrantyInput.value}`);
  });

  // --- Dropzone File Selection Preview ---
  document.querySelectorAll('[data-dropzone]').forEach((zone) => {
    const input = zone.querySelector('input[type="file"]');
    const list = zone.parentElement?.querySelector('[data-selected-files]');
    if (!input) return;

    const renderList = () => {
      if (!list) return;
      list.innerHTML = '';
      Array.from(input.files || []).forEach((file) => {
        const pill = document.createElement('div');
        pill.className = 'selected-file-pill';
        const kb = file.size < 1024 * 1024
          ? `${(file.size / 1024).toFixed(1)} KB`
          : `${(file.size / (1024 * 1024)).toFixed(1)} MB`;
        const nameSpan = document.createElement('span');
        nameSpan.textContent = file.name;
        const sizeSpan = document.createElement('span');
        sizeSpan.textContent = kb;
        pill.appendChild(nameSpan);
        pill.appendChild(sizeSpan);
        list.appendChild(pill);
      });
    };

    input.addEventListener('change', renderList);
    ['dragenter', 'dragover'].forEach((evt) => {
      zone.addEventListener(evt, (e) => {
        e.preventDefault();
        zone.classList.add('is-dragover');
      });
    });
    ['dragleave', 'drop'].forEach((evt) => {
      zone.addEventListener(evt, () => zone.classList.remove('is-dragover'));
    });
  });

  // --- Full-Screen Image Lightbox ---
  const lightbox = document.getElementById('imageLightbox');
  if (lightbox) {
    const triggers = Array.from(document.querySelectorAll('[data-lightbox-index]'));
    const imgEl = document.getElementById('lightboxImg');
    const captionEl = document.getElementById('lightboxCaption');
    const openLink = document.getElementById('lightboxOpen');
    const downloadLink = document.getElementById('lightboxDownload');
    const prevBtn = document.getElementById('lightboxPrev');
    const nextBtn = document.getElementById('lightboxNext');
    const closeBtn = document.getElementById('lightboxClose');
    let currentIdx = 0;

    function showSlide(idx) {
      if (!triggers.length) return;
      currentIdx = (idx + triggers.length) % triggers.length;
      const el = triggers[currentIdx];
      imgEl.src = el.dataset.src;
      imgEl.alt = el.dataset.caption || '';
      captionEl.textContent = el.dataset.caption || '';
      if (openLink) openLink.href = el.dataset.src;
      if (downloadLink) downloadLink.href = el.dataset.download || el.dataset.src;
      const showNav = triggers.length > 1;
      if (prevBtn) prevBtn.style.display = showNav ? '' : 'none';
      if (nextBtn) nextBtn.style.display = showNav ? '' : 'none';
    }

    function openLightbox(idx) {
      showSlide(idx);
      lightbox.classList.add('open');
      document.body.style.overflow = 'hidden';
    }

    function closeLightbox() {
      lightbox.classList.remove('open');
      document.body.style.overflow = '';
    }

    triggers.forEach((el) => {
      el.addEventListener('click', () => openLightbox(Number(el.dataset.lightboxIndex)));
    });

    prevBtn?.addEventListener('click', () => showSlide(currentIdx - 1));
    nextBtn?.addEventListener('click', () => showSlide(currentIdx + 1));
    closeBtn?.addEventListener('click', closeLightbox);

    lightbox.addEventListener('click', (e) => {
      if (e.target === lightbox || e.target.classList.contains('lightbox-stage')) {
        closeLightbox();
      }
    });

    document.addEventListener('keydown', (e) => {
      if (!lightbox.classList.contains('open')) return;
      if (e.key === 'Escape') closeLightbox();
      else if (e.key === 'ArrowLeft') showSlide(currentIdx - 1);
      else if (e.key === 'ArrowRight') showSlide(currentIdx + 1);
    });

    // Touch swipe support on mobile
    let touchStartX = 0;
    lightbox.addEventListener('touchstart', (e) => {
      touchStartX = e.changedTouches[0].clientX;
    }, { passive: true });
    lightbox.addEventListener('touchend', (e) => {
      const dx = e.changedTouches[0].clientX - touchStartX;
      if (Math.abs(dx) > 45 && triggers.length > 1) {
        showSlide(dx > 0 ? currentIdx - 1 : currentIdx + 1);
      }
    }, { passive: true });
  }

  // --- Bulk attachment selection on Edit page ---
  const bulkToggleBtn = document.getElementById('toggleSelectAllBtn');
  const bulkDeleteBtn = document.getElementById('deleteSelectedBtn');
  const bulkForm = document.getElementById('bulkDeleteForm');
  const checkboxes = Array.from(document.querySelectorAll('.attachment-checkbox'));

  if (checkboxes.length && bulkDeleteBtn && bulkForm) {
    const syncBulk = () => {
      const checked = checkboxes.filter((cb) => cb.checked);
      bulkDeleteBtn.disabled = checked.length === 0;
      bulkDeleteBtn.textContent = checked.length > 0
        ? `Delete Selected (${checked.length})`
        : 'Delete Selected';
      if (bulkToggleBtn) {
        bulkToggleBtn.textContent = checked.length === checkboxes.length ? 'Deselect All' : 'Select All';
      }
    };

    checkboxes.forEach((cb) => cb.addEventListener('change', syncBulk));
    bulkToggleBtn?.addEventListener('click', () => {
      const allChecked = checkboxes.every((cb) => cb.checked);
      checkboxes.forEach((cb) => { cb.checked = !allChecked; });
      syncBulk();
    });

    bulkDeleteBtn.addEventListener('click', () => {
      const checked = checkboxes.filter((cb) => cb.checked);
      if (!checked.length) return;
      const msg = checked.length === 1
        ? 'Delete this attachment permanently?'
        : `Delete these ${checked.length} attachments permanently?`;
      if (!confirm(msg)) return;
      bulkForm.querySelectorAll('input[name="attachment_ids"]').forEach((n) => n.remove());
      checked.forEach((cb) => {
        const inp = document.createElement('input');
        inp.type = 'hidden';
        inp.name = 'attachment_ids';
        inp.value = cb.dataset.attachmentId;
        bulkForm.appendChild(inp);
      });
      bulkForm.submit();
    });
  }
})();
