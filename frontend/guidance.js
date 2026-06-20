/**
 * UX Guidance System - Frontend Components
 * 
 * Provides:
 * - Guidance modals for validation
 * - Data quality warning banner
 * - Workflow step tracker
 * - Post-backtest feedback
 */

/**
 * Guidance Modal Component
 * Non-blocking, dismissible modal for guidance messages
 */
class GuidanceModal {
    constructor(message) {
        this.message = message;
        this.element = null;
    }
    
    render() {
        const levelClass = `guidance-${this.message.level}`;
        const html = `
            <div class="guidance-modal-overlay">
                <div class="guidance-modal ${levelClass}">
                    <div class="guidance-modal-header">
                        <h3 class="guidance-title">${this.message.title}</h3>
                        ${this.message.dismissible ? '<button class="guidance-close">✕</button>' : ''}
                    </div>
                    <div class="guidance-modal-body">
                        <p class="guidance-description">${this.message.description}</p>
                    </div>
                    <div class="guidance-modal-footer">
                        <button class="guidance-action-btn" onclick="this.parentElement.parentElement.parentElement.remove()">
                            ${this.message.action_text || 'Got it'}
                        </button>
                        ${this.message.action_url ? `<a href="${this.message.action_url}" class="guidance-link">Learn more →</a>` : ''}
                    </div>
                </div>
            </div>
        `;
        this.element = document.createElement('div');
        this.element.innerHTML = html;
        
        // Close button
        const closeBtn = this.element.querySelector('.guidance-close');
        if (closeBtn) {
            closeBtn.addEventListener('click', () => this.remove());
        }
        
        return this.element;
    }
    
    show() {
        if (!this.element) this.render();
        document.body.appendChild(this.element);
    }
    
    remove() {
        if (this.element) this.element.remove();
    }
}


/**
 * Data Quality Warning Banner
 */
class DataQualityBanner {
    constructor(qualityReport) {
        this.report = qualityReport;
        this.element = null;
    }
    
    render() {
        const status = this.report.status || 'unknown';
        const score = (this.report.score * 100).toFixed(0);
        const warnings = this.report.warnings || [];
        
        if (status === 'ok') return null;
        
        const bannerType = status === 'degraded' ? 'warning' : 'error';
        const html = `
            <div class="quality-banner quality-banner-${bannerType}">
                <div class="quality-banner-content">
                    <span class="quality-icon">⚠️</span>
                    <div class="quality-text">
                        <strong>Data Quality: ${status.toUpperCase()}</strong>
                        <small>Score: ${score}% • ${warnings[0] || 'Check details'}</small>
                    </div>
                </div>
                <button class="quality-banner-close">✕</button>
            </div>
        `;
        
        this.element = document.createElement('div');
        this.element.innerHTML = html;
        
        // Close button
        this.element.querySelector('.quality-banner-close').addEventListener('click', () => {
            this.remove();
        });
        
        return this.element;
    }
    
    show(container = '#app-header') {
        const elm = this.render();
        if (elm) {
            const target = document.querySelector(container) || document.body;
            target.insertBefore(elm, target.firstChild);
        }
    }
    
    remove() {
        if (this.element) this.element.remove();
    }
}


/**
 * Workflow Step Tracker
 */
class WorkflowTracker {
    constructor(container = '#workflow-tracker') {
        this.container = document.querySelector(container);
        this.steps = [
            { id: 1, title: "Load Stock", active: false },
            { id: 2, title: "Select Strategy", active: false },
            { id: 3, title: "Set Date Range", active: false },
            { id: 4, title: "Run Backtest", active: false },
        ];
    }
    
    render() {
        if (!this.container) return;
        
        const html = `
            <div class="workflow-tracker">
                ${this.steps.map((step, idx) => `
                    <div class="workflow-step ${step.active ? 'active' : ''}" data-step="${step.id}">
                        <div class="step-number">${idx + 1}</div>
                        <div class="step-title">${step.title}</div>
                        ${idx < this.steps.length - 1 ? '<div class="step-connector"></div>' : ''}
                    </div>
                `).join('')}
            </div>
        `;
        
        this.container.innerHTML = html;
    }
    
    setStep(stepId) {
        this.steps = this.steps.map(s => ({
            ...s,
            active: s.id <= stepId
        }));
        this.render();
    }
}


/**
 * Empty State Component
 */
class EmptyState {
    constructor() {
        this.element = null;
    }
    
    render() {
        const html = `
            <div class="empty-state">
                <div class="empty-state-icon">📊</div>
                <h2>Welcome to NEPSE Strategy Dashboard</h2>
                <p>Load a stock to get started with quantitative analysis</p>
                <div class="empty-state-suggestions">
                    <h4>Suggested stocks:</h4>
                    <div class="chip-group">
                        <button class="chip" onclick="loadStockData('NABIL', true)">NABIL</button>
                        <button class="chip" onclick="loadStockData('CIT', true)">CIT</button>
                        <button class="chip" onclick="loadStockData('NEPSE', true)">NEPSE</button>
                        <button class="chip" onclick="loadStockData('SBI', true)">SBI</button>
                    </div>
                </div>
            </div>
        `;
        
        this.element = document.createElement('div');
        this.element.innerHTML = html;
        return this.element;
    }
    
    show(container = '#main-content') {
        const target = document.querySelector(container);
        if (target) {
            target.innerHTML = '';
            target.appendChild(this.render());
        }
    }
}


/**
 * Backtest Feedback Component
 */
class BacktestFeedback {
    constructor(result) {
        this.result = result;
        this.element = null;
    }
    
    render() {
        const level = this.result.level || 'info';
        const icon = this.result.title.includes('📈') ? '📈' : 
                     this.result.title.includes('Loss') ? '📉' : '📊';
        
        const html = `
            <div class="backtest-feedback feedback-${level}">
                <div class="feedback-header">
                    <span class="feedback-icon">${icon}</span>
                    <h3>${this.result.title}</h3>
                </div>
                <div class="feedback-body">
                    <p>${this.result.description}</p>
                </div>
                <div class="feedback-footer">
                    <button class="feedback-btn" onclick="this.parentElement.parentElement.remove()">
                        ${this.result.action_text || 'Continue'}
                    </button>
                </div>
            </div>
        `;
        
        this.element = document.createElement('div');
        this.element.innerHTML = html;
        return this.element;
    }
    
    show(container = '#backtest-results') {
        const target = document.querySelector(container);
        if (target) {
            target.insertBefore(this.render(), target.firstChild);
        }
    }
}


/**
 * Validation Modal Manager
 * Shows validation issues before backtest execution
 */
class ValidationManager {
    static async validateAndShow(symbol, strategy, startDate, endDate) {
        try {
            const response = await fetch(
                `/api/backtest/validate?symbol=${symbol}&strategy=${strategy}&start_date=${startDate}&end_date=${endDate}`
            );
            const validation = await response.json();
            
            // Show guidance messages
            for (const msg of (validation.guidance_messages || [])) {
                const guidance = {
                    type: msg.type,
                    title: msg.title,
                    description: msg.description,
                    action_text: "Continue",
                    level: msg.type === 'error' ? 'critical' : msg.type === 'warning' ? 'warning' : 'info',
                    dismissible: true,
                };
                new GuidanceModal(guidance).show();
            }
            
            return validation.is_valid;
        } catch (err) {
            console.error('Validation error:', err);
            return false;
        }
    }
}


/**
 * Initialize guidance system
 */
function initGuidanceSystem() {
    // Show workflow tracker
    const tracker = new WorkflowTracker();
    tracker.render();
    
    // Check for empty state
    const symbolInput = document.querySelector('input[name="symbol"]');
    if (!symbolInput || !symbolInput.value) {
        new EmptyState().show();
    }
    
    console.log('✅ UX Guidance System initialized');
}

// Auto-initialize on page load
document.addEventListener('DOMContentLoaded', () => {
    initGuidanceSystem();
});
