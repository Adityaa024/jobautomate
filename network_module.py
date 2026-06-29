import time
import random
from playwright.sync_api import Page

class AutomatedNetworker:
    """
    Playwright-based module to search for recruiters or engineers at a target company
    and send personalized connection requests with a specific Job ID.
    """
    
    def __init__(self, page: Page, max_daily_requests: int = 15):
        self.page = page
        self.max_daily_requests = max_daily_requests
        self.requests_sent_today = 0

    def random_sleep(self, min_time: float = 2.5, max_time: float = 6.2):
        """Mimics human hesitation to avoid anti-bot detection."""
        time.sleep(random.uniform(min_time, max_time))

    def search_and_connect(self, company_name: str, job_role: str, job_id: str, profile_first_name: str):
        """
        Executes a LinkedIn search for recruiters at the company and attempts to connect.
        """
        if self.requests_sent_today >= self.max_daily_requests:
            print("Daily connection limit reached. Halting networker to protect account.")
            return False

        print(f"Searching for connections at {company_name}...")
        
        # URL encode the search query: e.g., "Tech Solutions Corp Recruiter"
        search_query = f"{company_name} Recruiter"
        search_url = f"https://www.linkedin.com/search/results/people/?keywords={search_query.replace(' ', '%20')}"
        
        self.page.goto(search_url)
        self.page.wait_for_load_state('domcontentloaded')
        self.random_sleep(3, 5)

        # Locate the first valid profile card in the search results
        people_cards = self.page.locator("li.reusable-search__result-container")
        count = people_cards.count()

        if count == 0:
            print(f"No profiles found for {company_name}.")
            return False

        # Iterate through search results until a request is successfully sent
        for i in range(count):
            card = people_cards.nth(i)
            
            # Scroll element into view to mimic human browsing
            card.scroll_into_view_if_needed()
            self.random_sleep(1, 2)

            name_locator = card.locator("span[dir='ltr']").first
            target_name = name_locator.inner_text().split()[0] if name_locator.is_visible() else "there"

            # Check if we are already connected or if it's a LinkedIn Member (out of network)
            if card.locator("button:has-text('Message')").is_visible():
                continue # Already a 1st-degree connection
            
            if self._attempt_connection(card, target_name, company_name, job_role, job_id, profile_first_name):
                self.requests_sent_today += 1
                return True # Move on to the next company after one successful connection

        return False

    def _attempt_connection(self, card, target_name, company_name, job_role, job_id, profile_first_name) -> bool:
        """
        Handles the complex logic of finding and clicking the Connect button.
        """
        try:
            connect_btn = card.locator("button:has-text('Connect')")
            
            if connect_btn.is_visible():
                connect_btn.click()
            else:
                # Fallback: "Connect" might be hidden inside the "More" dropdown (common for recruiters)
                more_btn = card.locator("button:has-text('More')")
                if more_btn.is_visible():
                    more_btn.click()
                    self.random_sleep(1, 1.5)
                    dropdown_connect = self.page.locator("div.artdeco-dropdown__content button:has-text('Connect')")
                    if dropdown_connect.is_visible():
                        dropdown_connect.click()
                    else:
                        # Sometimes only 'Follow' or 'Message' (Premium InMail) is available
                        return False
                else:
                    return False

            return self._handle_connection_modal(target_name, company_name, job_role, job_id, profile_first_name)

        except Exception as e:
            print(f"Failed to connect with {target_name}: {e}")
            return False

    def _handle_connection_modal(self, target_name, company_name, job_role, job_id, profile_first_name) -> bool:
        """
        Navigates the modal to add a personalized note and send the request.
        """
        self.random_sleep(1.5, 3)
        
        # Sometimes LinkedIn asks to verify if you know the person by requiring an email
        if self.page.locator("label:has-text('Email')").is_visible():
            print("Email verification required. Skipping this profile.")
            self.page.locator("button[aria-label='Dismiss']").click()
            return False

        add_note_btn = self.page.locator("button:has-text('Add a note')")
        if add_note_btn.is_visible():
            add_note_btn.click()
            self.random_sleep(1, 2)

            message = (
                f"Hi {target_name},\n\n"
                f"I recently applied for the {job_role} role (ID: {job_id}) at {company_name}. "
                f"I've been following the engineering team's work and would love to connect to learn "
                f"more about your experience there.\n\n"
                f"Best,\n{profile_first_name}"
            )
            
            # Type out the message cleanly
            text_area = self.page.locator("textarea[name='message']")
            text_area.click()
            self.page.keyboard.press("Control+A")
            self.page.keyboard.press("Backspace")
            text_area.fill(message)
            self.random_sleep(2, 4)

            # Send the request
            send_btn = self.page.locator("button:has-text('Send')")
            if send_btn.is_visible() and send_btn.is_enabled():
                send_btn.click()
                print(f"Connection request sent to {target_name} at {company_name}.")
                self.random_sleep(3, 5)
                return True

        return False
