import json
import re
import time
import os
import google.generativeai as genai
from playwright.sync_api import Page

class AutoApplier:
    """
    Playwright-based AutoApplier module for LinkedIn & Indeed Easy Apply flows.
    Parses dynamic forms, maps fields using Regex, and falls back to an LLM
    for complex screener questions.
    """
    
    def __init__(self, page: Page, profile_path: str, screener_path: str, llm_api_key: str):
        self.page = page
        
        # Load user configs
        try:
            with open(profile_path, 'r') as f:
                self.profile_config = json.load(f)
        except Exception as e:
            print(f"Failed to load profile config: {e}")
            self.profile_config = {}

        try:
            with open(screener_path, 'r') as f:
                self.screener_answers = json.load(f)
        except Exception as e:
            print(f"Failed to load screener answers: {e}")
            self.screener_answers = {}
            
        # Initialize LLM (Using Google Gemini API as requested for the fallback 'Brain')
        genai.configure(api_key=llm_api_key)
        self.llm_model = genai.GenerativeModel('gemini-1.5-flash')

    def start_application(self):
        """
        The Easy Apply State Machine. Iterates through the multi-step modal until closed.
        """
        print("Starting Easy Apply flow...")
        max_steps = 15
        step = 0
        
        while step < max_steps:
            try:
                # Wait dynamically for the modal content to fully load (network idle is better than hard sleep)
                self.page.wait_for_load_state('domcontentloaded')
                self.page.wait_for_timeout(1500) # Minor buffer for internal React/Vue renders
                
                if self.is_application_submitted():
                    print("Success! Application submitted.")
                    break
                    
                self.fill_form_fields()
                
                if not self.click_next_or_submit():
                    print(f"Step {step}: Stuck on form. 'Next' or 'Submit' button not found or disabled.")
                    self.handle_stuck_state()
                    break
                    
            except Exception as e:
                print(f"Unexpected error during step {step}: {e}")
                self.handle_stuck_state()
                break
                
            step += 1

    def fill_form_fields(self):
        """
        Scans DOM for standard input types and attempts to inject profile data.
        """
        # Prioritize resilient CSS locators for form controls
        elements = self.page.locator("input:visible, textarea:visible, select:visible, [role='combobox']:visible")
        count = elements.count()
        
        for i in range(count):
            el = elements.nth(i)
            
            # Determine field type
            tag_name = el.evaluate("el => el.tagName").lower()
            field_type = el.get_attribute("type") or tag_name
            
            # Skip hidden, read-only, or file inputs
            if field_type == "hidden" or field_type == "file" or el.get_attribute("readonly"):
                continue
                
            label_text = self.get_label_for_element(el)
            if not label_text:
                continue
                
            # Attempt to parse via Regex
            matched_value = self.match_field_to_config(label_text)
            
            if matched_value is not None:
                self.inject_value(el, matched_value, tag_name, field_type)
            else:
                # LLM Fallback (The "Brain")
                llm_value = self.ask_llm_for_answer(label_text, field_type)
                if llm_value is not None:
                    self.inject_value(el, llm_value, tag_name, field_type)
                    
    def get_label_for_element(self, element) -> str:
        """
        Extracts the semantic label of an input element.
        """
        # 1. Check aria-label
        aria_label = element.get_attribute("aria-label")
        if aria_label:
            return aria_label.strip()
            
        # 2. Check explicitly linked <label for="id">
        id_attr = element.get_attribute("id")
        if id_attr:
            label_el = self.page.locator(f"label[for='{id_attr}']")
            if label_el.count() > 0 and label_el.first.is_visible():
                return label_el.first.inner_text().strip()
                
        # 3. Check implicitly wrapped <label> <input/> </label>
        parent_label = element.locator("xpath=ancestor::label")
        if parent_label.count() > 0:
            return parent_label.first.inner_text().strip()
            
        # 4. Sometimes spans acting as labels just before the input
        prev_sibling = element.locator("xpath=preceding-sibling::*[1]")
        if prev_sibling.count() > 0:
            return prev_sibling.first.inner_text().strip()
            
        return ""

    def match_field_to_config(self, label: str):
        """
        Hardcoded fast regex mapping for standard fields.
        """
        label_lower = label.lower()
        
        # Contact Info
        if re.search(r'mobile|phone|telephone', label_lower):
            return self.profile_config.get("personal_information", {}).get("phone_number")
        if re.search(r'email', label_lower):
            return self.profile_config.get("personal_information", {}).get("email")
        if re.search(r'first name', label_lower):
            return self.profile_config.get("personal_information", {}).get("first_name")
        if re.search(r'last name', label_lower):
            return self.profile_config.get("personal_information", {}).get("last_name")
            
        # University/Education
        if re.search(r'university|college|school', label_lower):
            return "SRM Institute of Science and Technology"
        if re.search(r'degree', label_lower):
            return "B.Tech in Computer Science and Engineering"
            
        # Fast screener config matches
        for key, value in self.screener_answers.items():
            if key.lower() in label_lower:
                return value
                
        return None

    def inject_value(self, element, value, tag_name: str, field_type: str):
        """
        Interacts with Playwright locator to inject the data robustly.
        """
        try:
            role = element.get_attribute("role")
            if role == "combobox":
                element.click()
                self.page.wait_for_timeout(500)
                option = self.page.locator(f"[role='option']:has-text('{value}')").first
                if option.is_visible():
                    option.click()
            elif tag_name == "select":
                # Select dropdowns usually map by visible text or value
                element.select_option(label=str(value))
            elif field_type in ["checkbox", "radio"]:
                # Handle booleans
                if str(value).lower() in ["yes", "true", "1", "y"]:
                    element.check()
                elif str(value).lower() in ["no", "false", "0", "n"]:
                    element.uncheck()
            else:
                # Text inputs and textareas
                element.click()
                self.page.keyboard.press("Control+A")
                self.page.keyboard.press("Backspace")
                element.fill(str(value))
        except Exception as e:
            print(f"Failed to inject value '{value}' into {tag_name} ({field_type}): {e}")

    def ask_llm_for_answer(self, question_text: str, field_type: str):
        """
        The LLM Fallback Parser ("The Brain").
        Invoked when Regex fails on complex screener questions.
        """
        prompt = f'''
You are an automated job application assistant filling out a form field.

Candidate Profile JSON:
{json.dumps(self.profile_config, indent=2)}

Standard Screener Answers JSON:
{json.dumps(self.screener_answers, indent=2)}

Form Question Label: "{question_text}"
Field HTML Type: {field_type}

Based on the candidate's profile and screener answers, what is the best answer to this question?
CRITICAL: Return ONLY the machine-readable value to inject into the form. Do not include any conversational text, explanations, or quotes.
- If it asks for an integer (e.g. years of experience), return just the integer (e.g., 2).
- If it is a boolean question (checkbox/radio), return Yes or No.
- If it asks for a technology/skill link, output the exact link or text required.
'''
        try:
            response = self.llm_model.generate_content(prompt)
            answer = response.text.strip().replace('"', '').replace("'", "").strip('.')
            print(f"LLM Answer generated for '{question_text}': {answer}")
            return answer
        except Exception as e:
            print(f"LLM API Error: {e}")
            return None

    def click_next_or_submit(self) -> bool:
        """
        Evaluates buttons on the page to progress the modal.
        """
        buttons = [
            "button:has-text('Next')",
            "button:has-text('Continue')",
            "button:has-text('Review')",
            "button:has-text('Submit application')",
            "button:has-text('Submit')"
        ]
        
        for selector in buttons:
            btn = self.page.locator(selector).first
            if btn.is_visible() and btn.is_enabled():
                print(f"Clicking progress button: {selector}")
                btn.click()
                return True
                
        return False

    def is_application_submitted(self) -> bool:
        """
        Detects if the modal reached the success state.
        """
        success_locators = [
            "text='Application submitted'",
            "text='Your application was sent'",
            "text='Done'",
            "[aria-label='Dismiss']" # Often appears after submission
        ]
        
        for loc in success_locators:
            if self.page.locator(loc).is_visible():
                return True
        return False

    def handle_stuck_state(self):
        """
        Anti-stuck mechanism: Logs error, saves screenshot, closes modal, and skips job.
        """
        print("Application flow stuck. Executing Anti-Stuck recovery...")
        
        # 1. Take debug screenshot
        timestamp = int(time.time())
        screenshot_path = f"debug_stuck_modal_{timestamp}.png"
        self.page.screenshot(path=screenshot_path)
        print(f"Screenshot saved for debugging: {screenshot_path}")
        
        # 2. Attempt to gracefully close the modal
        close_buttons = [
            "button[aria-label='Dismiss']",
            "button[aria-label='Close']",
            "svg[data-test-icon='close-small']"
        ]
        
        for loc in close_buttons:
            close_btn = self.page.locator(loc).first
            if close_btn.is_visible():
                close_btn.click()
                
                # 3. Handle 'Discard application?' confirmation dialogs
                self.page.wait_for_timeout(1000)
                discard_btn = self.page.locator("button:has-text('Discard')").first
                if discard_btn.is_visible():
                    discard_btn.click()
                print("Modal closed forcefully. Skipping to next job.")
                return
                
        print("Failed to close modal. Hard page reload recommended.")

