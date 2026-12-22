document.addEventListener("DOMContentLoaded", function () {
    const featureTabs = document.querySelectorAll(".feature-tab");
    const featureTitle = document.getElementById("feature-title");
    const featureText = document.getElementById("feature-text");
    const visualSymbol = document.getElementById("visual-symbol");
    const visualCaption = document.getElementById("visual-caption");
    const featurePanel = document.getElementById("feature-panel");

    if (!featureTabs.length || !featureTitle || !featureText) return;

    const featureContent = {
        workflow: {
            title: "Connect your entire workflow",
            description:
                "Stop juggling disparate tools and spreadsheets. IntelliTrack brings your defect tracking, sprints, and resolution workflows into one unified platform, keeping all project data, communication, and progress in one place.",
            svg: '<svg width="44" height="44" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="3"/></svg>',
            caption: "One unified workflow"
        },
        coordination: {
            title: "Coordinate teams with speed",
            description:
                "Bring developers, testers, reporters, and administrators together. Track ownership, communicate updates, and coordinate issue resolution efficiently through one collaborative workspace.",
            svg: '<svg width="44" height="44" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>',
            caption: "Better team coordination"
        },
        rework: {
            title: "Eliminate rework",
            description:
                "Keep issue details, comments, activity history, and resolution updates organized. Reduce repeated work and help your team move from reporting to verification with greater clarity.",
            svg: '<svg width="44" height="44" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><polyline points="23 4 23 10 17 10"/><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/></svg>',
            caption: "Simplified issue management"
        },
        scaling: {
            title: "Scale your success without limits",
            description:
                "Understand project performance through dashboards, issue analytics, and progress insights. Identify bottlenecks and make informed decisions as your projects grow.",
            svg: '<svg width="44" height="44" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><line x1="18" y1="20" x2="18" y2="10"/><line x1="12" y1="20" x2="12" y2="4"/><line x1="6" y1="20" x2="6" y2="14"/></svg>',
            caption: "Insights for better decisions"
        }
    };

    const reducedMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    let switchTimer = null;

    function applyContent(content) {
        featureTitle.textContent = content.title;
        featureText.textContent = content.description;
        if (visualSymbol) visualSymbol.innerHTML = content.svg;
        if (visualCaption) visualCaption.textContent = content.caption;
    }

    function activateFeature(tab) {
        if (tab.classList.contains("active")) return;
        const content = featureContent[tab.dataset.feature];
        if (!content) return;

        featureTabs.forEach((item) => item.classList.remove("active"));
        tab.classList.add("active");

        if (switchTimer) clearTimeout(switchTimer);

        if (featurePanel && !reducedMotion) {
            featurePanel.classList.add("is-switching");
            switchTimer = setTimeout(() => {
                applyContent(content);
                featurePanel.classList.remove("is-switching");
            }, 130);
        } else {
            applyContent(content);
        }
    }

    featureTabs.forEach((tab) => {
        tab.addEventListener("mouseenter", () => activateFeature(tab));
        tab.addEventListener("click", () => activateFeature(tab));
        tab.addEventListener("focus", () => activateFeature(tab));
    });
});
