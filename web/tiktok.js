/* =====================================================
   TELEGRAM WEB APP INIT
===================================================== */

const tg = window.Telegram?.WebApp;

if (tg) {
    tg.ready();
    tg.expand();
    tg.setHeaderColor("#000000");
    tg.setBackgroundColor("#000000");
}

const initData = tg?.initData || "";


/* =====================================================
   STATE
===================================================== */

let videos = [];
let referralId = "";
let globalMuted = true;
let currentLanguage = "ar";


/* =====================================================
   TRANSLATIONS
===================================================== */

const translations = {
    ar: {
        title: "🎵 TikTok",
        empty: "لا توجد فيديوهات بعد.",
        like: "❤️",
        share: "↗️",
        copied: "تم نسخ الرابط",
        shareTitle: "شارك الفيديو"
    },
    en: {
        title: "🎵 TikTok",
        empty: "No videos yet.",
        like: "❤️",
        share: "↗️",
        copied: "Link copied",
        shareTitle: "Share video"
    }
};

function tr(key) {
    return translations[currentLanguage]?.[key]
        || translations.ar[key]
        || key;
}


/* =====================================================
   INIT
===================================================== */

document.addEventListener("DOMContentLoaded", () => {
    // استخرج referral id من query string
    const params = new URLSearchParams(window.location.search);
    referralId = params.get("q") || "";

    // زر الرجوع
    const backBtn = document.getElementById("backButton");
    if (backBtn) {
        backBtn.href = referralId
            ? `/?q=${referralId}`
            : "/";
    }

    // عنوان الصفحة
    const titleEl = document.getElementById("pageTitle");
    if (titleEl) titleEl.textContent = tr("title");

    // اللغة
    if (tg?.initDataUnsafe?.user?.language_code?.startsWith("en")) {
        currentLanguage = "en";
    }

    // حمّل الفيديوهات
    loadVideos();

    // زر الكتم
    const muteBtn = document.getElementById("muteBtn");
    if (muteBtn) {
        muteBtn.addEventListener("click", () => {
            globalMuted = !globalMuted;
            applyMute();
            muteBtn.textContent = globalMuted ? "🔇" : "🔊";
            if (!globalMuted) {
                const active = getActiveVideo();
                if (active) active.play().catch(() => {});
            }
        });
    }
});


/* =====================================================
   API HELPER
===================================================== */

async function apiFetch(url) {
    return fetch(url, {
        headers: {
            "X-Telegram-Init-Data": initData
        }
    });
}


/* =====================================================
   LOAD VIDEOS
===================================================== */

async function loadVideos() {
    const root = document.getElementById("tiktokFeedRoot");
    if (!root) return;

    try {
        const response = await apiFetch("/api/tiktok/videos");
        const data = await response.json();

        if (!data.ok) {
            showEmpty(root, data.error || "Error");
            return;
        }

        videos = data.videos || [];

        if (!videos.length) {
            showEmpty(root, tr("empty"));
            return;
        }

        renderFeed(root);
        initPlayer();

    } catch (error) {
        console.error(error);
        showEmpty(root, "Connection error");
    }
}


/* =====================================================
   SHOW EMPTY
===================================================== */

function showEmpty(root, message) {
    root.innerHTML = `
        <div class="tiktok-empty">
            <div class="icon">🎬</div>
            <p>${escapeHtml(message)}</p>
        </div>
    `;
}


/* =====================================================
   RENDER FEED
===================================================== */

function renderFeed(root) {
    // progress dots
    const dotsHTML = videos.map((v, i) =>
        `<div class="dot${i === 0 ? " active" : ""}"></div>`
    ).join("");

    // slides
    const slidesHTML = videos.map((v, i) => `
        <div class="tiktok-slide" data-id="${v.id}">
            <video
                src="${escapeHtml(v.url)}"
                playsinline
                webkit-playsinline
                loop
                preload="metadata"
                ${i === 0 ? "autoplay muted" : ""}
            ></video>

            <div class="tiktok-play-overlay" id="overlay-${v.id}">
                <div class="icon">▶</div>
            </div>

            <div class="tiktok-actions">
                <button
                    class="act like"
                    data-id="${v.id}"
                    type="button"
                    aria-label="Like"
                >
                    ❤️
                    <span class="count" id="like-count-${v.id}">0</span>
                </button>

                <button
                    class="act share"
                    data-id="${v.id}"
                    type="button"
                    aria-label="Share"
                >
                    ↗️
                </button>
            </div>

            <div class="tiktok-meta">
                <div class="username">
                    <span>@user${escapeHtml(referralId)}</span>
                    <span class="badge">✓</span>
                </div>
                ${v.caption ? `<div class="caption">${escapeHtml(v.caption)}</div>` : ""}
            </div>
        </div>
    `).join("");

    root.innerHTML = `
        <div class="tiktok-progress" id="progressDots">${dotsHTML}</div>
        <div class="tiktok-feed" id="feed">${slidesHTML}</div>
    `;
}


/* =====================================================
   PLAYER
===================================================== */

function getActiveSlide() {
    const slides = document.querySelectorAll(".tiktok-slide");
    const mid = window.innerHeight / 2;

    for (const slide of slides) {
        const rect = slide.getBoundingClientRect();
        if (rect.top <= mid && rect.bottom >= mid) {
            return slide;
        }
    }
    return slides[0] || null;
}

function getActiveVideo() {
    const slide = getActiveSlide();
    return slide ? slide.querySelector("video") : null;
}

function applyMute() {
    document.querySelectorAll(".tiktok-slide video").forEach(v => {
        v.muted = globalMuted;
    });
}

function initPlayer() {
    const feed = document.getElementById("feed");
    if (!feed) return;

    const slides = Array.from(feed.querySelectorAll(".tiktok-slide"));
    const dots = Array.from(document.querySelectorAll("#progressDots .dot"));

    // IntersectionObserver
    const observer = new IntersectionObserver((entries) => {
        entries.forEach(entry => {
            const slide = entry.target;
            const video = slide.querySelector("video");
            const idx = slides.indexOf(slide);

            if (entry.isIntersecting && entry.intersectionRatio >= 0.6) {
                video.muted = globalMuted;
                video.play().catch(() => {});
                dots.forEach((d, i) => d.classList.toggle("active", i === idx));
            } else {
                video.pause();
            }
        });
    }, {
        threshold: [0, 0.6, 0.9],
        root: feed
    });

    slides.forEach(s => observer.observe(s));

    // Tap to play/pause
    slides.forEach(slide => {
        const video = slide.querySelector("video");
        const overlay = slide.querySelector(".tiktok-play-overlay");

        slide.addEventListener("click", (e) => {
            if (e.target.closest(".tiktok-actions")) return;

            if (video.paused) {
                video.play().catch(() => {});
                overlay?.classList.remove("show");
            } else {
                video.pause();
                overlay?.classList.add("show");
            }
        });

        video.addEventListener("play", () => {
            overlay?.classList.remove("show");
        });

        video.addEventListener("pause", () => {
            overlay?.classList.add("show");
        });
    });

    // Likes (localStorage)
    const likes = getLikes();

    document.querySelectorAll(".act.like").forEach(btn => {
        const id = btn.dataset.id;

        if (likes[id]) {
            btn.classList.add("liked");
            const cnt = document.getElementById(`like-count-${id}`);
            if (cnt) cnt.textContent = "1";
        }

        btn.addEventListener("click", (e) => {
            e.stopPropagation();
            const current = getLikes();

            if (current[id]) {
                delete current[id];
                btn.classList.remove("liked");
                const cnt = document.getElementById(`like-count-${id}`);
                if (cnt) cnt.textContent = "0";
            } else {
                current[id] = true;
                btn.classList.add("liked");
                const cnt = document.getElementById(`like-count-${id}`);
                if (cnt) cnt.textContent = "1";
            }

            saveLikes(current);
            haptic("selection");
        });
    });

    // Share
    document.querySelectorAll(".act.share").forEach(btn => {
        btn.addEventListener("click", (e) => {
            e.stopPropagation();
            const url = window.location.href;

            if (tg) {
                try {
                    tg.openTelegramLink(
                        `https://t.me/share/url?url=${encodeURIComponent(url)}`
                    );
                    return;
                } catch (err) { /* ignore */ }
            }

            if (navigator.share) {
                navigator.share({ url }).catch(() => {});
            } else if (navigator.clipboard) {
                navigator.clipboard.writeText(url).then(() => {
                    alert(tr("copied"));
                }).catch(() => {});
            }
        });
    });

    // Autoplay first video
    setTimeout(() => {
        const firstVideo = slides[0]?.querySelector("video");
        if (firstVideo) {
            firstVideo.muted = globalMuted;
            firstVideo.play().catch(() => {});
        }
    }, 300);
}


/* =====================================================
   LIKES STORAGE
===================================================== */

function getLikes() {
    try {
        return JSON.parse(localStorage.getItem("tiktok_likes") || "{}");
    } catch (e) {
        return {};
    }
}

function saveLikes(obj) {
    try {
        localStorage.setItem("tiktok_likes", JSON.stringify(obj));
    } catch (e) { /* ignore */ }
}


/* =====================================================
   HAPTIC
===================================================== */

function haptic(type = "selection") {
    try {
        if (!tg?.HapticFeedback) return;
        if (type === "success") {
            tg.HapticFeedback.notificationOccurred("success");
        } else {
            tg.HapticFeedback.selectionChanged();
        }
    } catch (e) { /* ignore */ }
}


/* =====================================================
   ESCAPE HTML
===================================================== */

function escapeHtml(str) {
    return String(str)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#039;");
}
