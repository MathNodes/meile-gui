from kivy.properties import BooleanProperty, StringProperty, ObjectProperty, NumericProperty, BooleanProperty
from kivy.utils import get_color_from_hex
from kivy.core.window import Window
from kivy.metrics import dp
from kivy.core.clipboard import Clipboard
from kivy.animation import Animation
from kivy.clock import Clock, mainthread
from kivy.uix.recycleview.views import RecycleDataViewBehavior
from kivy.uix.recycleview import RecycleView
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.screenmanager import Screen, SlideTransition
from kivy.uix.behaviors import ButtonBehavior
from kivymd.uix.label import MDLabel
from kivymd.uix.card import MDCard
from kivymd.uix.dialog import MDDialog
from kivymd.uix.button import MDFlatButton, MDRaisedButton, MDFillRoundFlatButton
from kivymd.uix.tooltip import MDTooltip
from kivymd.uix.boxlayout import MDBoxLayout
from kivymd.uix.gridlayout import MDGridLayout
from kivymd.uix.floatlayout import MDFloatLayout
from kivymd.uix.menu import MDDropdownMenu
from kivymd.uix.list import OneLineIconListItem
from kivymd.uix.behaviors import HoverBehavior
from kivymd.uix.behaviors.elevation import RectangularElevationBehavior
from kivyoav.delayed import delayable
from kivy_garden.mapview import MapView, MapSource

from functools import partial
from subprocess import Popen, TimeoutExpired
from urllib3.exceptions import InsecureRequestWarning
from copy import deepcopy
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from os import path
from time import sleep 
from threading import Thread, Event
import requests
import re
import psutil
import time
import json
import webbrowser
import sys
from timeit import default_timer as timer

from typedef.konstants import IBCTokens, HTTParams, MeileColors, NodeKeys, ConfParams, SMSConf
from typedef.win import WindowNames
from conf.meile_config import MeileGuiConfig
from cli.wallet import HandleWalletFunctions
from cli.sentinel import NodeTreeData
from cli.btcpay import BTCPayGreenfield
from cli.plan_api import MeilePlanAPI
import main.main as Meile
from adapters import HTTPRequests
from ui.interfaces import TXContent, ConnectionDialog, QRDialogContent, QRDialogZanoContent, QRDialogV2RayContent
from coin_api.get_price import GetPriceAPI
from adapters.ChangeDNS import ChangeDNS
from kivy.uix.recyclegridlayout import RecycleGridLayout
from helpers.helpers import format_byte_size
from helpers.share import share_details
from fiat.stripe_pay.dist import scrtsxx
from utils.qr import QRCode
from utils.nowcurrencies import get_currency_logo_path, get_icon_url

def coin_decimals(coin):
    return IBCTokens.AMOUNT_DECIMALS.get(str(coin).lower(), 8)


def format_coin_amount(amount, coin=None, decimals=None):
    if decimals is None:
        decimals = coin_decimals(coin)

    return f"{float(amount):.{decimals}f}"


class WalletInfoContent(BoxLayout):
    def __init__(self, seed_phrase, name, address, password, **kwargs):
        super(WalletInfoContent, self).__init__(**kwargs)
        self.seed_phrase = seed_phrase
        self.wallet_address = address
        self.wallet_password = password
        self.wallet_name = name
        
    def copy_seed_phrase(self):
        Clipboard.copy(self.seed_phrase)
        self.AnimateCopiedLabel()
        
    def AnimateCopiedLabel(self):
        label = MDLabel(text='Seed Phrase Copied!',
                      theme_text_color="Custom",
                      text_color=get_color_from_hex("#fcb711"),
                      font_size=dp(10))
        self.ids.seed_box.add_widget(label)

        anim = Animation(color=(0, 0, 0, 1), duration=.2) + Animation(color=get_color_from_hex("#fcb711"), duration=.2)
        anim.repeat = True
                
        anim.start(label)
            
        return label
    
class SeedInfoContent(BoxLayout):
    def __init__(self, seed_phrase, **kwargs):
        super(SeedInfoContent, self).__init__(**kwargs)
        self.seed_phrase = seed_phrase
        
    def copy_seed_phrase(self):
        Clipboard.copy(self.seed_phrase)
        self.AnimateCopiedLabel()
        
    def AnimateCopiedLabel(self):
        label = MDLabel(text='Seed Phrase Copied!',
                      theme_text_color="Custom",
                      text_color=get_color_from_hex("#fcb711"),
                      font_size=dp(10))
        self.ids.seed_box.add_widget(label)

        anim = Animation(color=(0, 0, 0, 1), duration=.2) + Animation(color=get_color_from_hex("#fcb711"), duration=.2)
        anim.repeat = True
                
        anim.start(label)
            
        return label
    
class RatingContent(MDBoxLayout):
    naddress = StringProperty()
    moniker  = StringProperty()
    
    def __init__(self, moniker, naddress):
        super(RatingContent, self).__init__()
        self.naddress = naddress
        self.moniker  = moniker
    
    def get_font(self):
        Config = MeileGuiConfig()
        return Config.resource_path(MeileColors.FONT_FACE)
    
    def SubmitRating(self, rating, node_address):
        MeileConfig = MeileGuiConfig()
        CONFIG = MeileConfig.read_configuration(MeileGuiConfig.CONFFILE)
        MNAPI = CONFIG['network'].get('mnapi', HTTParams.SERVER_URL)
        UUID = Meile.app.root.get_screen(WindowNames.PRELOAD).UUID
        try:
            rating_dict = {'uuid' : "%s" % UUID, 'address' : "%s" % node_address, "rating" : rating}
            Request = HTTPRequests.MakeRequest()
            http = Request.hadapter()
            if MNAPI != HTTParams.SERVER_URL:
                req = http.post(MNAPI + HTTParams.API_RATING_ENDPOINT, json=rating_dict)
            else:
                req = http.post(HTTParams.SERVER_URL + HTTParams.API_RATING_ENDPOINT, json=rating_dict)
            if req.status_code == 200:
                print("Rating Sent")
                return 0
            else:
                print("Error submitting rating")
                return 1
        except Exception as e:
            print(str(e))
            pass
        
    def return_rating_value(self):
        return self.ids.rating_slider.value
    
    
class HyperlinkLabel(ButtonBehavior, MDLabel, HoverBehavior):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        #self.bind(size=self.update_size)
        self.color = get_color_from_hex(MeileColors.MEILE)
        self.cursor = 'arrow'

    def on_enter(self, *args):
        Window.set_system_cursor('hand')

    def on_leave(self, *args):
        Window.set_system_cursor('arrow')
        
    def on_release(self):
        webbrowser.open(self.url)  # Open the URL when the label is clicked

    def update_size(self, *args):
        self.size = self.texture_size  # Ensure label size matches text size
        
class HyperlinkImageButton(MDFlatButton, MDTooltip, HoverBehavior):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        #self.bind(size=self.update_size)
        #self.color = get_color_from_hex(MeileColors.MEILE)
        self.cursor = 'arrow'

    def on_enter(self, *args):
        Window.set_system_cursor('hand')

    def on_leave(self, *args):
        Window.set_system_cursor('arrow')
        
    def on_release(self):
        webbrowser.open(self.url)  # Open the URL when the label is clicked

    #def update_size(self, *args):
    #    self.size = self.texture_size  # Ensure label size matches text size
     
class ShareTypeDialog(BoxLayout):
    
    def select_share_type(self, instance, value, proto):
        if not value:
            return
        mw = Meile.app.root.get_screen(WindowNames.MAIN_WINDOW)
        mw.closeDialog(None)
        #self.closeDialog()
        # proto is the code of the radio button ("wg", "awg", "v2", "xr",
        # "hy2"); helpers.share builds the string, the QR code and the hint
        # for it. The main screen knows the node the user is connected to, its
        # name ends up in the shared string / QR code.
        moniker = getattr(mw, 'NodeCarouselData', {}).get('moniker')
        connected_content = QRDialogV2RayContent()
        uri, qr_img, warning = share_details(proto, moniker)
        connected_content.ids.uri.text = uri
        connected_content.ids.qr_img.source = qr_img
        connected_content.ids.warning_comment.text = warning
           
        
        self.dialog = MDDialog(
            title="Connection Sharing",
            type="custom",
            content_cls=connected_content,
            md_bg_color=get_color_from_hex(MeileColors.BLACK),
            buttons=[
                    MDRaisedButton(
                        text="OK",
                        theme_text_color="Custom",
                        text_color=get_color_from_hex(MeileColors.BLACK),
                        on_release=self.closeDialog
                    ),
                ]
        )
        self.dialog.open()
        
    def closeDialog(self, inst):
        try:
            self.dialog.dismiss()
            self.dialog = None
        except:
            print("Dialog is NONE")
            return
    
class SubTypeDialog(BoxLayout):
    
    def __init__(self, rvclass, price, hourly_price, moniker, naddress):
        super(SubTypeDialog, self).__init__()
        self.rvclass      = rvclass
        self.price        = price
        self.hourly_price = hourly_price
        self.moniker      = moniker
        self.naddress     = naddress
        print(self.price)
        print(self.hourly_price)
        print(self.moniker)
        print(self.naddress)
        

        
    def select_sub_type(self,instance, value, type):
        self.rvclass.closeDialog(None)
        
        if type == "gb":
            #print("You have selected bandwidth (GB)")
            #print(f"{self.price}\n{self.moniker}\n{self.naddress}")
            subscribe_dialog = SubscribeContent(self.price, self.moniker, self.naddress, False)
            
        else:
            #print("You have selected hourly (days)")
            #print(f"{self.hourly_price}\n{self.moniker}\n{self.naddress}")
            subscribe_dialog = SubscribeContent(self.hourly_price, self.moniker, self.naddress, True)
            
        
        if not self.rvclass.dialog:
            self.rvclass.dialog = MDDialog(
                title="Node:",
                type="custom",
                content_cls=subscribe_dialog,
                md_bg_color=get_color_from_hex(MeileColors.BLACK),
                buttons=[
                    MDFlatButton(
                        text="CANCEL",
                        theme_text_color="Custom",
                        text_color=Meile.app.theme_cls.primary_color,
                        on_release=self.rvclass.closeDialog
                    ),
                    MDRaisedButton(
                        text="SUBSCRIBE",
                        theme_text_color="Custom",
                        text_color=get_color_from_hex(MeileColors.BLACK),
                        on_release=partial(self.rvclass.subscribe, subscribe_dialog)
                    ),
                ],
            )
            self.rvclass.dialog.open()
            
class SubscribeContent(BoxLayout):
    price_text = StringProperty()
    moniker = StringProperty()
    naddress = StringProperty()
    coin_price = "0.00"
    
    menu = None
    def __init__ (self, price, moniker, naddress, hourly):
        super(SubscribeContent, self).__init__()
        
        self.price_text = price
        self.moniker    = moniker
        self.naddress   = naddress
        self.hourly     = hourly
        self.price_api = GetPriceAPI()
        self.price_cache = {}
        self.parse_coin_deposit(IBCTokens.ibc_coins[0])
        
        menu_items = [
            {
                "viewclass": "IconListItem",
                "icon": "circle-multiple",
                "text": f"{i}",
                "height": dp(56),
                "on_release": lambda x=f"{i}": self.set_item(x),
            } for i in IBCTokens.ibc_coins[:-1] #+ ['xmr']
        ]
        self.menu = MDDropdownMenu(
            caller=self.ids.drop_item,
            background_color=get_color_from_hex(MeileColors.BLACK),
            items=menu_items,
            position="center",
            width_mult=4,
        )
        self.menu.bind()
        self.ids.drop_item.current_item = IBCTokens.ibc_coins[0]
        self.ids.price.text = self.price_text.replace(' ', '\n').rstrip()
        self.parse_coin_deposit(self.ids.drop_item.current_item)
        self.build()
        
    def build(self):
        if self.hourly:
            self.ids.slider1_value.text = str(int(self.ids.slider1.value)) + " days"
            self.ids.slider1.max = 30
            self.ids.slider1.value = 7
            
        self.update_deposit_and_usd(self.ids.drop_item.current_item) 

    def get_font(self):
        Config = MeileGuiConfig()
        return Config.resource_path(MeileColors.FONT_FACE)
    
    def set_item(self, text_item):
        self.ids.drop_item.set_item(text_item)
    
        def after_deposit_updated(deposit_text):
            try:
                amount = float(deposit_text)
            except ValueError:
                amount = 0.0
            self.get_usd(text_item, amount)  # Use the freshly computed value
    
        self.parse_coin_deposit(text_item, callback=after_deposit_updated)
    
        try:
            self.menu.dismiss()
        except Exception as e:
            print(str(e))
        
    def parse_coin_deposit(self, mu_coin, callback=None):
        try:
            slider_val = int(self.ids.slider1.value)
            multiplier = slider_val * 24 if self.hourly else slider_val
    
            # Case 1: price_text exists
            if self.price_text:
                try:
                    mu_coin_amt = re.findall(r'([0-9]+.[0-9]+)' + mu_coin, self.price_text)[0]
                    amount = float(mu_coin_amt)
                except IndexError:
                    amount = float(self.ids.price.text.split(IBCTokens.ibc_coins[0])[0])
    
                deposit = round(multiplier * amount, 4)
                self.ids.deposit.text = str(deposit)
                if callback:
                    callback(self.ids.deposit.text)
                return self.ids.deposit.text
    
            # Case 2: fallback to price.text
            elif self.ids.price.text:
                if mu_coin == "xmr":
                    self.refresh_price('xmr', cache=30)
                    mu_coin_amt = re.findall(r'([0-9]+.[0-9]+)' + IBCTokens.ibc_coins[0], self.price_text)[0]
                    deposit_dvpn = round(multiplier * float(mu_coin_amt), 4)
    
                    deposit_xmr = round(
                        (deposit_dvpn *
                         self.price_cache[IBCTokens.ibc_coins[0]]["price"] *
                         ConfParams.XMRPAYADJ) /
                        self.price_cache['xmr']['price'], 12)
    
                    self.ids.deposit.text = str(deposit_xmr)
                else:
                    amount = float(self.ids.price.text.split(IBCTokens.ibc_coins[0])[0])
                    deposit = round(multiplier * amount, 4)
                    self.ids.deposit.text = str(deposit)
    
                if callback:
                    callback(self.ids.deposit.text)
                return self.ids.deposit.text
    
            # Case 3: fallback value
            else:
                self.ids.deposit.text = "0.0"
                if callback:
                    callback("0.0")
                return "0.0"
    
        except Exception as e:
            print(f"parse_coin_deposit error: {e}")
            self.ids.deposit.text = "0.0"
            if callback:
                callback("0.0")
            return "0.0"
        
    def return_deposit_text(self):
        if not self.hourly:
            return (self.ids.deposit.text, self.naddress, self.moniker, int(self.ids.slider1.value), self.hourly, self.ids.drop_item.current_item)
        else:
            return (self.ids.deposit.text, self.naddress, self.moniker, int(self.ids.slider1.value)*24, self.hourly, self.ids.drop_item.current_item)
    
    def return_sub_type(self):
        try: 
            if self.hourly:
                return " days"
            else:
                return " GB" 
        except AttributeError:
            return " GB"   
            
    def refresh_price_async(self, mu_coin="p2p", cache=30, callback=None):
        def fetch_price():
            try:
                if mu_coin not in self.price_cache or time.time() - self.price_cache[mu_coin]["time"] > cache:
                    response = self.price_api.get_usd(mu_coin)
                    price = float(response['price'])
                    self.price_cache[mu_coin] = {
                        "price": price,
                        "time": time.time()
                    }
            except Exception as e:
                print(f"Error fetching price for {mu_coin}: {e}")
                Clock.schedule_once(partial(setattr, self.ids.usd_price, 'text', "Error"), 0)
    
            if callback:
                Clock.schedule_once(lambda dt: callback(), 0)
    
        Thread(target=fetch_price, daemon=True).start()

        
    def update_usd_label(self, mu_coin, amount):
        if mu_coin in self.price_cache:
            try:
                price = self.price_cache[mu_coin]["price"]
                usd_value = round(price * float(amount), 3)
                self.ids.usd_price.text = f"${usd_value}"
            except Exception as e:
                print(f"Error updating USD label: {e}")
                self.ids.usd_price.text = "Error"
        else:
            self.ids.usd_price.text = "Fetching..."
            self.refresh_price_async(mu_coin, cache=30, callback=lambda: self.update_usd_label(mu_coin, amount))

    
    # used for slider's on_touch_move            
    def update_deposit_and_usd(self, mu_coin):
        def after_deposit_updated(deposit_text):
            try:
                amount = float(deposit_text)
            except ValueError:
                amount = 0.0
            self.get_usd(mu_coin, amount)
    
        self.parse_coin_deposit(mu_coin, callback=after_deposit_updated)
 
    def get_usd(self, mu_coin, amount):
        self.ids.usd_price.text = "Fetching..."
        self.refresh_price_async(mu_coin, cache=30, callback=lambda: self.update_usd_label(mu_coin, amount))

    
class PlanSubscribeContent(BoxLayout):

    price_text = StringProperty()
    white_label = StringProperty()
    nnodes = StringProperty()
    logo_image = StringProperty()

    menu = None
    def __init__ (self, price, white_label, nnodes, logo_image):
        super(PlanSubscribeContent, self).__init__()

        # Init the class
        self.price_api = GetPriceAPI()
        self.price_cache = {}

        # None until a payment option is picked.  The deposit is only adjusted
        # for the service fee once a rail other than the wallet is selected.
        self.pay_with = None

        self.price_text = ' '.join([price.split("p2p")[0], 'p2p'])
        self.parse_coin_deposit("p2p")

        self.white_label = white_label
        self.nnodes = str(nnodes)
        self.logo_image = logo_image

        menu_items = [
            {
                "viewclass": "IconListItem",
                "icon": "circle-multiple",
                "text": f"{i}",
                "height": dp(56),
                "on_release": lambda x=f"{i}": self.set_item(x),
            } for i in IBCTokens.ibc_coins[:-1]
        ]
        self.menu = MDDropdownMenu(
            caller=self.ids.drop_item,
            background_color=get_color_from_hex(MeileColors.BLACK),
            items=menu_items,
            position="center",
            width_mult=4,
        )
        self.menu.bind()
        self.ids.drop_item.current_item = IBCTokens.ibc_coins[0]
        self.parse_coin_deposit(self.ids.drop_item.current_item)
        self.update_deposit_and_usd(self.ids.drop_item.current_item)

    def return_deposit_text(self):
        return (self.ids.deposit.text, self.nnodes)

    def on_checkbox_active(self, pay_with: str, checkbox, value):
        if value is True:
            self.pay_with = pay_with
            if pay_with == "now":
                self.ids.drop_item.text = "firo"
                menu_items = [
                    {
                        "viewclass": "IconListItem",
                        "icon": "circle-multiple",
                        "text": f"{i}",
                        "height": dp(56),
                        "on_release": lambda x=f"{i}": self.set_item(x),
                    } for i in IBCTokens.NOWCOINS    
                ]
                self.menu.items = menu_items
                self.set_item(IBCTokens.NOWCOINS[0])
                
            elif pay_with == "btcpay":
                self.ids.drop_item.text = "xmr"
                menu_items = [
                    {
                        "viewclass": "IconListItem",
                        "icon": "circle-multiple",
                        "text": f"{i}",
                        "height": dp(56),
                        "on_release": lambda x=f"{i}": self.set_item(x),
                    } for i in IBCTokens.BTCPAYCOINS    
                ]
                self.menu.items = menu_items
                self.set_item(IBCTokens.BTCPAYCOINS[0])
                
            elif pay_with == "pirate":
                self.ids.drop_item.text = "arrr"
                menu_items = [
                    {
                        "viewclass": "IconListItem",
                        "icon": "circle-multiple",
                        "text": f"{i}",
                        "height": dp(56),
                        "on_release": lambda x=f"{i}": self.set_item(x),
                    } for i in IBCTokens.PRIVACYCOINS  
                ]
                self.menu.items = menu_items
                self.set_item("arrr")
                
            else:
                self.ids.drop_item.text = "p2p"
                menu_items = [
                    {
                        "viewclass": "IconListItem",
                        "icon": "circle-multiple",
                        "text": f"{i}",
                        "height": dp(56),
                        "on_release": lambda x=f"{i}": self.set_item(x),
                    } for i in IBCTokens.ibc_coins[:-1]
                ]
                self.menu.items = menu_items
                self.set_item(IBCTokens.ibc_coins[0])
                
    def set_item(self, text_item):
        self.ids.drop_item.set_item(text_item)
    
        def on_deposit_updated(deposit_text):
            match = re.match(r"([0-9]+(?:\.[0-9]+)?)", str(deposit_text))
            amt = match.groups()[0] if match else 0.0
            self.get_usd(text_item, amt)
    
        self.parse_coin_deposit(text_item, callback=on_deposit_updated)
    
        try:
            self.menu.dismiss()
        except TypeError as e:
            print(str(e))
                
    def parse_coin_deposit(self, mu_coin, callback=None):
        self.price_text_copy = self.price_text
        self.selected_mu_coin = mu_coin
        self.deposit_callback = callback
    
        def after_dvpn_fetched(dt):
            if mu_coin != "p2p":
                self.refresh_price_async(mu_coin, cache=30, callback=self.after_both_prices_fetched)
            else:
                self.after_both_prices_fetched(None)
    
        self.refresh_price_async("p2p", cache=30, callback=after_dvpn_fetched)
    


    def after_both_prices_fetched(self, dt):
        mu_coin = self.selected_mu_coin
        price_text = self.price_text_copy
        month = int(self.ids.slider1.value)
        price = price_text.split("p2p")[0].strip()
        print(f"PRICE IS: {price}")
    
        try:
            if mu_coin == "p2p":
                value = float(price.strip())
            else:
                p2p_price = self.price_cache.get("p2p", {}).get("price", 0) or 0
                coin_price = self.price_cache.get(mu_coin, {}).get("price", 0) or 0
                # A failed price lookup is cached as 0. Guard against the
                # resulting ZeroDivisionError so a single unavailable price
                # (e.g. dcr) cannot crash the dialog.
                if not p2p_price or not coin_price:
                    raise KeyError(mu_coin)
                value = round(
                    float(price.strip()) *
                    p2p_price /
                    round(coin_price, 8), 8
                )
            amount = month * value
            if value != 0 and self.pay_with not in (None, "wallet"):
                # Every rail but the wallet itself charges the service fee
                # (ConfParams.BTCPAYADJ), so the deposit shown is the amount
                # that is actually sent.  The fee is not applied a second time
                # when the invoice is created (see subscribe()).
                amount *= ConfParams.BTCPAYADJ
            if value == 0:
                deposit_text = "0"
            elif self.pay_with == "btcpay":
                # BTCPay coins are rendered with the precision declared in
                # IBCTokens.AMOUNT_DECIMALS (8 decimals when unlisted).
                deposit_text = format_coin_amount(amount, mu_coin)
            elif "btc" in mu_coin:
                deposit_text = f"{amount:.8f}"
            else:
                deposit_text = f"{amount:.5f}"
            self.ids.deposit.text = deposit_text
    
            if self.deposit_callback:
                self.deposit_callback(deposit_text)
    
        except KeyError as e:
            print(f"Missing price data: {e}")
            self.ids.deposit.text = "Unavailable"
            if self.deposit_callback:
                self.deposit_callback("Unavailable")

    def refresh_price_async(self, mu_coin="p2p", cache=30, callback=None):
        def fetch_price():
            if mu_coin not in self.price_cache or time.time() - self.price_cache[mu_coin]["time"] > cache:
                try:
                    response = self.price_api.get_usd(mu_coin)
                    price = float(response['price'])
                    self.price_cache[mu_coin] = {
                        "price": price,
                        "time": time.time()
                    }
                except Exception as e:
                    print(f"Error fetching price for {mu_coin}: {e}")
                    self.price_cache[mu_coin] = {
                                            "price": 0,
                                            "time": time.time()
                                        }
            if callback:
                Clock.schedule_once(callback, 0)
        Thread(target=fetch_price, daemon=True).start()
                            

    def get_usd(self, mu_coin, amount):
        self.ids.usd_price.text = "Fetching..."
    
        def update_label(dt):
            if mu_coin in self.price_cache:
                try:
                    price = self.price_cache[mu_coin]["price"]
                    usd_value = round(price * float(amount), 3)
                    self.ids.usd_price.text = f"${usd_value}"
                except Exception as e:
                    print(f"Error in update_label: {e}")
                    self.ids.usd_price.text = "Error"
            else:
                self.ids.usd_price.text = "Unavailable"
    
        self.refresh_price_async(mu_coin, cache=30, callback=update_label)
    
    # used for slider's on_touch_move
    def update_deposit_and_usd(self, coin):
        def on_deposit_updated(deposit_text):
            match = re.match(r"([0-9]+(?:\.[0-9]+)?)", str(deposit_text))
            amt = match.groups()[0] if match else 0.0
            self.get_usd(coin, amt)
    
        self.parse_coin_deposit(coin, callback=on_deposit_updated)
                
    def get_font(self):
        Config = MeileGuiConfig()
        return Config.resource_path(MeileColors.FONT_FACE)
            
class ProcessingSubDialog(BoxLayout):
    moniker = StringProperty()
    naddress = StringProperty()
    deposit = StringProperty()
    
    def __init__(self, moniker, naddress, deposit):
        super(ProcessingSubDialog, self).__init__()
        self.moniker = moniker
        self.naddress = naddress
        self.deposit = deposit
        
    def get_font(self):
        Config = MeileGuiConfig()
        return Config.resource_path(MeileColors.FONT_FACE)
    
        
    
class IconListItem(OneLineIconListItem):
    icon = StringProperty()


class NodeRV(RecycleView):    
    pass

class NodeRV2(RecycleView):    
    pass

class NodeRVSub(RecycleView):    
    pass

class OnHoverMDRaisedButton(MDFlatButton, HoverBehavior):
    def on_enter(self, *args):
        self.md_bg_color = get_color_from_hex("#fad783")
        Window.set_system_cursor('arrow')
        
    def on_leave(self, *args):
        '''The method will be called when the mouse cursor goes beyond
        the borders of the current widget.'''

        self.md_bg_color = get_color_from_hex("#fcb711")
        Window.set_system_cursor('arrow')

# deprecated
class NodeRow(MDGridLayout):
    moniker = StringProperty()
    location = StringProperty()
    protocol = StringProperty()
    node_type = StringProperty()
    expires = StringProperty()
    
    def get_font(self):
        Config = MeileGuiConfig()
        return Config.resource_path(MeileColors.FONT_FACE)

# deprecated    
class NodeDetails(MDGridLayout):
    sub_id = StringProperty()
    allocated = StringProperty()
    consumed  = StringProperty()
    deposit = StringProperty()
    score = StringProperty()
    votes = StringProperty()
    formula = StringProperty()
    node_address = StringProperty()
    dialog = None

    def unsubscribe_from_node(self, subId):

        self.dialog = MDDialog(
                title="Unsubscribe from ID: %s?" % subId,
                md_bg_color=get_color_from_hex(MeileColors.BLACK),
                buttons=[
                    MDFlatButton(
                        text="CANCEL",
                        theme_text_color="Custom",
                        text_color=get_color_from_hex(MeileColors.MEILE),
                        on_release=self.closeDialog
                    ),
                    MDRaisedButton(
                        text="UNSUBSCRIBE",
                        theme_text_color="Custom",
                        text_color=get_color_from_hex(MeileColors.BLACK),
                        on_release=partial(self.unsubscribe, subId)
                    ),
                ],
            )
        self.dialog.open()

    @delayable        
    def unsubscribe(self, subId, *kwargs):

        yield 0.3
        self.closeDialog(None)
        yield 0.6
        self.add_loading_popup("Unsubscribing to subscription id: %s" % subId)
        yield 0.6
        sleep(1)

        hwf = HandleWalletFunctions()
        t = Thread(target=lambda: hwf.unsubscribe(int(subId)))
        t.start()
        
        while t.is_alive():
            print(".", end="")
            sys.stdout.flush()
            yield 0.5

        self.closeDialog(None)

        TXDialog = TXContent()
        TXDialog.ids.message.text = hwf.unsub_result['message']
        TXDialog.ids.txhash.text  = hwf.unsub_result['hash']
        
        yield 0.3
        if not self.dialog:
            self.dialog = MDDialog(
                    title="Unsub Details",
                    type="custom",
                    content_cls=TXDialog,
                    md_bg_color=get_color_from_hex(MeileColors.BLACK),
                    buttons=[
                        MDRaisedButton(
                            text="OKAY",
                            theme_text_color="Custom",
                            text_color=get_color_from_hex(MeileColors.BLACK),
                            on_release=self.closeDialog
                        ),
                    ],
                )
            self.dialog.open()
            
    def add_loading_popup(self, title_text):
        self.dialog = None
        self.dialog = MDDialog(title=title_text,md_bg_color=get_color_from_hex(MeileColors.BLACK))
        self.dialog.open()
                
    def closeDialog(self, dt):
        try:
            self.dialog.dismiss()
            self.dialog = None
        except Exception as e:
            print(str(e))
            self.dialog = None
        
class NodeAccordion(ButtonBehavior, MDGridLayout):
    node = ObjectProperty()  # Main node info

    # https://github.com/kivymd/KivyMD/blob/master/kivymd/uix/expansionpanel/expansionpanel.py
    content = ObjectProperty()  # Node details....
    """
    Content of panel. Must be `Kivy` widget.

    :attr:`content` is an :class:`~kivy.properties.ObjectProperty`
    and defaults to `None`.
    """

    opening_transition = StringProperty("out_cubic")
    """
    The name of the animation transition type to use when animating to
    the :attr:`state` `'open'`.

    :attr:`opening_transition` is a :class:`~kivy.properties.StringProperty`
    and defaults to `'out_cubic'`.
    """

    opening_time = NumericProperty(0.2)
    """
    The time taken for the panel to slide to the :attr:`state` `'open'`.

    :attr:`opening_time` is a :class:`~kivy.properties.NumericProperty`
    and defaults to `0.2`.
    """

    closing_transition = StringProperty("out_sine")
    """
    The name of the animation transition type to use when animating to
    the :attr:`state` 'close'.

    :attr:`closing_transition` is a :class:`~kivy.properties.StringProperty`
    and defaults to `'out_sine'`.
    """

    closing_time = NumericProperty(0.2)
    """
    The time taken for the panel to slide to the :attr:`state` `'close'`.

    :attr:`closing_time` is a :class:`~kivy.properties.NumericProperty`
    and defaults to `0.2`.
    """
    
    _state = StringProperty("close")
    _anim_playing = False

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.mw = Meile.app.root.get_screen(WindowNames.MAIN_WINDOW)
        self.register_event_type("on_open")
        self.register_event_type("on_close")
        
        Clock.schedule_once(self.finish_init,0)

    def finish_init(self, dt):    
        self.add_widget(self.node)        

    def on_release(self):
        '''TODO:
        in first logic statement populate a MainScreen dictionary
        with current node address and ID.
        THis will be used when the user clicks on the subscription
        which expands it's contents, the MainScreen dictionary
        will be used to connect to subscription when the user
        clicks "Connect"
        Second logic statement (else) should reset the MainScreen
        dictionary to prior state.
        
        Use:
        content.node_address
        content.sub_id
        '''
        if len(self.children) == 1:
            self.add_widget(self.content)
            self.open_panel()
            self.dispatch("on_open")
        else:
            self.remove_widget(self.children[0])
            self.close_panel()
            self.dispatch("on_close")

    def on_open(self, *args):
        """Called when a panel is opened."""
        
        # Register the subscription for the connect button
        self.mw.SelectedSubscription['id']         = self.content.sub_id
        self.mw.SelectedSubscription['address']    = self.content.node_address
        self.mw.SelectedSubscription['protocol']   = self.node.protocol
        self.mw.SelectedSubscription['moniker']    = self.node.moniker
        self.mw.SelectedSubscription['allocated']  = self.content.allocated
        self.mw.SelectedSubscription['consumed']   = self.content.consumed
        self.mw.SelectedSubscription['expires']    = self.node.expires
        self.mw.SelectedSubscription['deposit']    = self.content.deposit
        
        

    def on_close(self, *args):
        """Called when a panel is closed."""
        
        # Unregister the subscription for the connect button
        self.mw.SelectedSubscription['id']          = None
        self.mw.SelectedSubscription['address']     = None
        self.mw.SelectedSubscription['protocol']    = None
        self.mw.SelectedSubscription['moniker']     = None
        self.mw.SelectedSubscription['allocated']   = None
        self.mw.SelectedSubscription['consumed']    = None
        self.mw.SelectedSubscription['expires']     = None
        self.mw.SelectedSubscription['deposit']     = None

    def close_panel(self) -> None:
        """Method closes the panel."""

        if self._anim_playing:
            return

        self._anim_playing = True
        self._state = "close"

        anim = Animation(
            height=self.children[0].height,
            d=self.closing_time,
            t=self.closing_transition,
        )
        anim.bind(on_complete=self._disable_anim)
        anim.start(self)

    def open_panel(self, *args) -> None:
        """Method opens a panel."""

        if self._anim_playing:
            return

        self._anim_playing = True
        self._state = "open"

        anim = Animation(
            height=self.content.height + self.height,
            d=self.opening_time,
            t=self.opening_transition,
        )
        # anim.bind(on_complete=self._add_content)
        anim.bind(on_complete=self._disable_anim)
        anim.start(self)

    def get_state(self) -> str:
        """Returns the state of panel. Can be `close` or `open` ."""

        return self._state

    def add_widget(self, widget, index=0, canvas=None):
        if isinstance(widget, NodeDetails):
            self.height = widget.height
        return super().add_widget(widget)

    def _disable_anim(self, *args):
        self._anim_playing = False

    def _add_content(self, *args):
        if self.content:
            self.content.y = dp(72)
            self.add_widget(self.content)


def parse_expiry(value):
    '''
    Parse the `expires` value of a plan subscription into a datetime, or None
    when it cannot be understood.

    The plan API stores the expiry as a MySQL timestamp and serializes it
    through Flask, which renders a datetime as an RFC 822 string
    ("Thu, 26 Mar 2026 19:37:52 GMT"). Other deployments / older payloads may
    carry an ISO string or a unix timestamp, so every known spelling is tried
    and an unknown value simply yields None.
    '''
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    text = str(value).strip()
    if not text:
        return None

    # RFC 822 / HTTP date, e.g. "Thu, 26 Mar 2026 19:37:52 GMT"
    try:
        return parsedate_to_datetime(text)
    except (TypeError, ValueError):
        pass

    # ISO / MySQL timestamp, with or without microseconds
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S",
                "%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S.%f",
                "%Y-%m-%d", "%b %d %Y, %I:%M %p"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue

    # Unix timestamp in seconds
    try:
        return datetime.fromtimestamp(float(text))
    except (TypeError, ValueError, OSError, OverflowError):
        return None


class PlanCard(MDCard):
    '''
    Subscription plan card of the PlanScreen.

    Renders every piece of information of a plan (name, price, reachable
    nodes/countries, subscription state) and keeps the whole invoice /
    subscription flow that used to live in the old `PlanRow`.

    Selecting the card (checkbox of the card) sets `MainWindow.PlanID` and
    filters the node list to the nodes that belong to the plan, so the card
    replaced the expand/collapse filtering of the old `PlanAccordion`.
    '''

    plan_name        = StringProperty()
    # Upper case variant rendered by the card. Kivy silently drops bindings of
    # the form `root.<property>.<method>()` (e.g. `root.plan_name.upper()`), so
    # the display string is kept in Python, see `on_plan_name`.
    plan_title       = StringProperty()

    num_of_nodes     = StringProperty()
    num_of_countries = StringProperty()
    cost             = StringProperty()
    denom            = StringProperty("p2p")
    logo_image       = StringProperty()
    uuid             = StringProperty()
    sub_id           = StringProperty()
    plan_id          = StringProperty()

    # Presentation
    price_usd   = StringProperty()
    price_coin  = StringProperty()
    usd_price   = NumericProperty(0)
    icon        = StringProperty("shield-check")
    accent      = StringProperty(MeileColors.UPLOAD)
    badge_text  = StringProperty("PLAN")

    # Subscription details (empty when the wallet is not subscribed)
    expires      = StringProperty()
    amount_paid  = StringProperty()
    amount_denom = StringProperty()

    has_subscription = BooleanProperty(False)
    # True while the wallet has a subscription record whose expiry is in the
    # future. `has_subscription` alone only says a record exists, which the
    # backend keeps around for a while after the plan has lapsed.
    is_active        = BooleanProperty(False)
    # True when a subscription record exists but its expiry has passed.
    expired          = BooleanProperty(False)
    selected         = BooleanProperty(False)

    plan_screen = ObjectProperty(None, allownone=True)

    _syncing_selector = False

    dialog = None

    # 8 byte hex payment id /v1/zano/getaddress issued for ADDRESS, shown as
    # the Payment ID of the Zano payment dialog.
    zano_payment_id = None

    def __init__(self, plan_name,
                       num_of_nodes,
                       num_of_countries,
                       cost,
                       logo_image,
                       uuid,
                       sub_id,
                       plan_id,
                       **kwargs):
        super(PlanCard, self).__init__(**kwargs)
        self.stop_event = Event()
        self.plan_name = plan_name
        self.num_of_nodes = num_of_nodes
        self.num_of_countries = num_of_countries
        self.cost = cost
        self.logo_image = logo_image
        self.uuid = uuid
        self.sub_id = sub_id
        self.plan_id = plan_id
        self._sync_price_text()

        print(f"uuid: {self.uuid}, plan_name: {self.plan_name}, sub_id: {self.sub_id}, plan_id: {self.plan_id}")

        self.invoice_result = {"success" : False, "id": None }
        self.now_invoice_id = None
        # BTCPay invoice of a plan subscription: its id, the wallet it was
        # created for (the plan API only credits a payment of that wallet) and
        # the invoice itself (see pay_meile_plan_with_btcpay).
        self.btcpay_tx_id = ""
        self.btcpay_buyer = ""
        self.new_invoice = {}

        self.dialog = None
        self.invoice_content = None
        self.now_status = {}
        self.now_payment_status = None
        self.now_pay_address = None
        self.now_pay_amount = None
        self.now_pay_currency = None
        self.now_pay_logo_path = None

    def get_font(self):
        Config = MeileGuiConfig()
        return Config.resource_path(MeileColors.FONT_FACE)

    def get_main_window(self):
        try:
            return Meile.app.root.get_screen(WindowNames.MAIN_WINDOW)
        except Exception as e:
            # The cards can be built before the main window is registered
            print(f"PlanCard.get_main_window: {str(e)}")
            return None

    def on_sub_id(self, instance, value):
        '''An empty `sub_id` means the wallet is not subscribed to the plan.'''
        self._refresh_subscription_state()

    def on_expires(self, instance, value):
        '''Re-evaluate the subscription state when the expiry date changes.'''
        self._refresh_subscription_state()

    def _refresh_subscription_state(self):
        '''
        Derive `has_subscription`, `expired` and `is_active` from the
        subscription id and the expiry date.

        A subscription whose expiry has passed is no longer active even while
        the plan API still reports it (the backend only purges the record on
        its own hourly schedule), so the card must not show the green ACTIVE
        badge for it.
        '''
        self.has_subscription = bool(self.sub_id)
        self.expired = self.has_subscription and self._expiry_passed(self.expires)
        self.is_active = self.has_subscription and not self.expired

    def _expiry_passed(self, value):
        '''True when the expiry date VALUE lies in the past.'''
        expiry = parse_expiry(value)
        if expiry is None:
            # A missing / unreadable date must not hide a working subscription
            return False
        now = datetime.now(expiry.tzinfo) if expiry.tzinfo else datetime.now()
        return expiry < now

    def on_plan_name(self, instance, value):
        self.plan_title = (value or "").upper()

    def on_cost(self, instance, value):
        self._sync_price_text()

    def on_denom(self, instance, value):
        self._sync_price_text()

    def on_usd_price(self, instance, value):
        self._sync_price_text()

    def _sync_price_text(self, *args):
        '''
        Build the two strings rendered by the card, `cost` holds the plan
        price in P2P and `usd_price` its p2p equivalent in USD.
        '''
        denom = (self.denom or "p2p").strip() or "p2p"
        self.price_coin = "%s %s" % (self.cost or "0", denom.upper())
        try:
            self.price_usd = "$%.2f" % float(self.usd_price)
        except (TypeError, ValueError):
            self.price_usd = "$0.00"

    @property
    def dialog_price(self):
        '''Price string expected by `PlanSubscribeContent` ("420 p2p").'''
        return "%s %s" % (self.cost or "0", "p2p")

    def on_selector_active(self, active):
        '''
        Called by the checkbox of the card, but also when the checkbox is
        updated programmatically (`apply_selection`). `_syncing_selector`
        guards the second case so the selection is not dispatched twice.
        '''
        if self._syncing_selector:
            return

        if self.plan_screen is not None:
            self.plan_screen.toggle_plan(self, active)
        else:
            self.apply_selection(active)

    def apply_selection(self, active, notify_map=True):
        '''
        Single place that keeps the checkbox, the card styling and the node
        filter in sync. `notify_map` is False when another card takes over the
        selection, so the node list is filtered only once.

        Selecting a plan is allowed even without an active subscription: it
        only previews the nodes that belong to the plan, which is how a user
        can compare the plans before buying one.
        '''
        active = bool(active)
        self.selected = active

        if 'selector' in self.ids:
            self._syncing_selector = True
            self.ids.selector.active = active
            self._syncing_selector = False

        if not notify_map:
            return

        mw = self.get_main_window()
        if mw is None:
            return

        if active:
            # Only a subscribed wallet can connect through the plan, so a
            # preview selection (no active subscription) leaves PlanID empty
            # and just filters the node list.
            mw.PlanID = self.sub_id if self.has_subscription else None
            t = Thread(target=lambda: self.filter_nodes(), daemon=True)
            t.start()
        else:
            mw.restore_results()

    def filter_nodes(self):
        '''
        Restrict the node list of the main window to the nodes of this plan.
        Runs on a worker thread, the actually UI refresh is scheduled on the
        main thread.
        '''
        try:
            Request = HTTPRequests.MakeRequest()
            http = Request.hadapter()
            req = http.get(HTTParams.PLAN_API + HTTParams.API_PLANS_NODES % self.uuid, auth=MeilePlanAPI.auth())

            plan_nodes_data = req.json() if req.status_code == 200 else None

            mw = self.get_main_window()
            if mw is None:
                return
            mw.NodeTree.search(key=NodeKeys.NodesInfoKeys[1], value=plan_nodes_data, perfect_match=True, is_list=True)
        except Exception as e:
            print(f"PlanCard.filter_nodes: {str(e)}")
            return

        Clock.schedule_once(lambda dt: self.get_main_window().refresh_country_recycler())

    def open_subscribe(self):
        
        item =  { "price": self.dialog_price, "white_label": self.plan_name, "nnodes": self.num_of_nodes, "logo_image": self.logo_image }
        
        subscribe_dialog = PlanSubscribeContent(**item)
        self.dialog = None
        self.dialog = MDDialog(
                title="Subscription Plan",
                type="custom",
                content_cls=subscribe_dialog,
                md_bg_color=get_color_from_hex(MeileColors.BLACK),
                buttons=[
                    MDFlatButton(
                        text="CANCEL",
                        theme_text_color="Custom",
                        text_color=get_color_from_hex(MeileColors.MEILE),
                        on_release=self.closeDialog
                    ),
                    MDRaisedButton(
                        text="SUBCRIBE",
                        theme_text_color="Custom",
                        text_color=get_color_from_hex(MeileColors.BLACK),
                        #on_release=partial(self.subscribe, subscribe_dialog=subscribe_dialog)
                        on_release=lambda x: self.subscribe(subscribe_dialog)
                    ),
                ],
            )
        self.dialog.open()
        
    
    def add_wallet_2plan(self, wallet, plan_id, duration, sub_id, uuid, amt, denom):
        plan_details = {"data": {"wallet" : wallet, "plan_id" : plan_id, "duration" : duration, "sub_id" : sub_id, "uuid" : uuid, "amt" : amt, "denom" : denom}}
        print(plan_details)
        SERVER_ADDRESS = scrtsxx.MEILE_PLAN_API
        API            = scrtsxx.MEILE_PLAN_ADD

        def worker():
            # The API adds the subscription on-chain which can take a while,
            # so the blocking request must never run on the Kivy UI thread.
            success = False
            try:
                Request = HTTPRequests.MakeRequest(TIMEOUT=120)
                http = Request.hadapter()
                print("Sending plan add request...")
                tx = http.post(SERVER_ADDRESS + API, json=plan_details, auth=MeilePlanAPI.auth())
                txJSON = tx.json()
                success = bool(txJSON.get('status'))
            except Exception as e:
                print(str(e))
                success = False
            # Update the dialog back on the UI thread.
            Clock.schedule_once(
                lambda dt: self.show_add_wallet_result(
                    f"{wallet} added to plan: {plan_id}",
                    "Error processing adding wallet to plan. If the invoice was paid, "
                    "please email support@mathnodes.com to gain assistance",
                    success), 0)

        Thread(target=worker, daemon=True).start()

    def show_add_wallet_result(self, success_title, error_title, success):
        '''Show the result of an add-wallet request (must run on the UI thread).'''
        if self.dialog:
            self.dialog.dismiss()
        self.dialog = None
        dialog_kwargs = {}
        if success:
            dialog_kwargs['md_bg_color'] = get_color_from_hex(MeileColors.BLACK)
        self.dialog = MDDialog(
                title=success_title if success else error_title,
                buttons=[
                    MDRaisedButton(
                        text="CLOSE",
                        theme_text_color="Custom",
                        text_color=MeileColors.BLACK,
                        on_release=self.closeDialog
                    ),
                ],
                **dialog_kwargs
            )
        self.dialog.open()
            
    def add_wallet_2alloc(self, wallet, node, gb):
        plan_details = {'wallet' : wallet, 'gb' : gb, 'node' : node}
        print(plan_details)
        SERVER_ADDRESS = HTTParams.PLAN_API
        API            = "/v1/allocate"

        def worker():
            # The API allocates the subscription on-chain which can take a
            # while, so the blocking request must never run on the UI thread.
            success = False
            try:
                Request = HTTPRequests.MakeRequest(TIMEOUT=120)
                http = Request.hadapter()
                print("Sending allocate add request...")
                tx = http.post(SERVER_ADDRESS + API, json=plan_details, auth=MeilePlanAPI.auth())
                txJSON = tx.json()
                success = bool(txJSON.get('status'))
            except Exception as e:
                print(str(e))
                success = False
            # Update the dialog back on the UI thread.
            Clock.schedule_once(
                lambda dt: self.show_add_wallet_result(
                    f"{wallet} successfully added to subscription.",
                    "Error processing adding wallet to plan. If the invoice was paid, "
                    "please email support@mathnodes.com to gain assistance",
                    success), 0)

        Thread(target=worker, daemon=True).start()

    
    @delayable
    def subscribe(self, subscribe_dialog, payg=False, payg_dialog=None, data=None, *kwargs):
        CONFIG = MeileGuiConfig()
        conf = CONFIG.read_configuration(MeileGuiConfig.CONFFILE)
        self.ADDRESS = conf['wallet'].get("address")
        
        self.payg = payg
        print(f"self.payg: {self.payg}")
        
        if not self.ADDRESS:
            if self.dialog:
                self.dialog.dismiss()
            self.dialog = None
            self.dialog = MDDialog(
                    title="Please create a Sentinel wallet before subscribing to a plan. The wallet is used for gas fees on the Sentinel network. We provide you with coins for gas fees after subscribing to a plan.",
                    md_bg_color=get_color_from_hex(MeileColors.BLACK),
                    buttons=[
                        MDFlatButton(
                            text="OKAY",
                            theme_text_color="Custom",
                            text_color=get_color_from_hex(MeileColors.MEILE),
                            on_release=self.closeDialog
                        ),
                    ]
                )
            self.dialog.open()
            return
        
        if not self.payg:
            deposit = subscribe_dialog.ids.deposit.text
            nnodes = subscribe_dialog.nnodes
            mu_coin = subscribe_dialog.ids.drop_item.current_item
            # ``deposit`` already carries the service fee for every rail but
            # the wallet (see PlanSubscribeContent.after_both_prices_fetched),
            # so ``usd`` is the amount to charge as-is.
            usd = round(float(deposit) * subscribe_dialog.price_cache[mu_coin]["price"], 5)
            
        else:
            deposit = data[0]
            mu_coin = data[-1]
            nnodes = 1
            usd = round(float(deposit) * payg_dialog.price_cache[mu_coin]["price"], 5)
            
        
        # Parse all the coins without u-unit
        #if mu_coin.startswith("u"):
        #    mu_coin = mu_coin.lstrip('u')

        # use the price caching directly from subscribe_dialog
        
        
        print(f"Deposit {deposit} {mu_coin} for {nnodes} nodes. usd value is: {usd}")
        
        # usd value must be multiplu for nnodes (?)

        # sub_node = subscribe_dialog.return_deposit_text()
        # deposit = self.reparse_coin_deposit(sub_node[0])

        # Declare method here so we can pass it as callback variable to methods
        if not self.payg:
            self.on_success_subscription = lambda: self.add_wallet_2plan(
                                                                        wallet=self.ADDRESS,
                                                                        plan_id=self.plan_id,
                                                                        duration=subscribe_dialog.ids.slider1.value,
                                                                        sub_id=self.sub_id,
                                                                        uuid=self.uuid,
                                                                        amt=int(float(deposit) * IBCTokens.SATOSHI) if mu_coin in IBCTokens.ibc_coins else float(deposit),
                                                                        denom=mu_coin
                                                                    )
        else:
            self.on_success_subscription_payg = lambda: self.add_wallet_2alloc(
                                                                        wallet=self.ADDRESS,
                                                                        node=data[1],
                                                                        gb=data[3]
                                                                    )
        if not subscribe_dialog:
            if self.dialog:
                self.dialog.dismiss()
            self.dialog = None
            self.dialog = MDDialog(
                    title="Waiting for invoice to be paid...",
                    md_bg_color=get_color_from_hex(MeileColors.BLACK),
                    buttons=[
                        MDFlatButton(
                            text="CANCEL",
                            theme_text_color="Custom",
                            text_color=get_color_from_hex(MeileColors.MEILE),
                            on_release=self.cancel_payment
                        ),
                    ]
                )
            self.dialog.open()
            yield 0.6
            self.start_payment_thread(usd)
            return
        
        elif subscribe_dialog.pay_with == "wallet":
            self.pay_meile_plan_with_wallet(deposit, mu_coin, usd, self.on_success_subscription)
            
        elif subscribe_dialog.pay_with == "btcpay":
            if self.dialog:
                self.dialog.dismiss()
            self.dialog = None
            self.dialog = MDDialog(
                    title="Waiting for invoice to be paid...",
                    md_bg_color=get_color_from_hex(MeileColors.BLACK),
                    buttons=[
                        MDFlatButton(
                            text="CANCEL",
                            theme_text_color="Custom",
                            text_color=get_color_from_hex(MeileColors.MEILE),
                            on_release=self.cancel_payment
                        ),
                    ]
                )
            self.dialog.open()
            yield 0.6
            self.start_payment_thread(usd)
            
        elif subscribe_dialog.pay_with == "pirate":
            
            
            if mu_coin in ["arrr", "pivx"]:
                zaddress = self.check_invoice_status_pirate(address=True, coin=mu_coin)
                
                price_api = GetPriceAPI()
                arrrusd = price_api.get_usd(mu_coin)
                cost = usd
                total_arrr = round(float(cost) / float(arrrusd['price']),2)
                total_arrr_text = format_coin_amount(total_arrr, mu_coin)
                
                
                if self.dialog:
                    self.dialog.dismiss()
                    
                self.dialog = None
                    
                self.invoice_content = QRDialogContent()
                self.invoice_content.ids.zaddress_field.text = zaddress
                self.invoice_content.ids.price_field.text = f"{total_arrr_text} {mu_coin}"
    
                # Generate QR Code
                QRcode = QRCode()
                if mu_coin == "arrr":
                    coin_uri = f"pirate:{zaddress}?amount={total_arrr_text}"
                else:
                    coin_uri = f"{mu_coin}:{zaddress}?amount={total_arrr_text}"
                self.invoice_content.ids.qr_img.source = QRcode.generate_qr_code(coin_uri, mu_coin) 
    
                self.dialog = MDDialog(
                    title="Waiting for invoice to be paid...",
                    type="custom",
                    content_cls=self.invoice_content,
                    md_bg_color=get_color_from_hex(MeileColors.BLACK),
                    buttons=[
                            MDFlatButton(
                                text="CANCEL",
                                theme_text_color="Custom",
                                text_color=get_color_from_hex(MeileColors.MEILE),
                                on_release=self.cancel_payment
                            ),
                        ]
                )
                self.dialog.open()
                yield 0.6
                self.start_payment_thread_pirate(total_arrr, mu_coin)
                
            elif mu_coin == "firo":
                zaddress = self.check_invoice_status_firo(address=True)
                
                price_api = GetPriceAPI()
                arrrusd = price_api.get_usd("firo")
                cost = usd
                total_arrr = round(float(cost) / float(arrrusd['price']),2)
                total_arrr_text = format_coin_amount(total_arrr, mu_coin)
                
                
                if self.dialog:
                    self.dialog.dismiss()
                    
                self.dialog = None
                    
                self.invoice_content = QRDialogContent()
                self.invoice_content.ids.zaddress_field.text = zaddress
                self.invoice_content.ids.price_field.text = f"{total_arrr_text} Firo"
    
                # Generate QR Code
                QRcode = QRCode()
                coin_uri = f"{mu_coin}:{zaddress}?amount={total_arrr_text}"
                self.invoice_content.ids.qr_img.source = QRcode.generate_qr_code(coin_uri, "firo") 
    
                self.dialog = MDDialog(
                    title="Waiting for invoice to be paid...",
                    type="custom",
                    content_cls=self.invoice_content,
                    md_bg_color=get_color_from_hex(MeileColors.BLACK),
                    buttons=[
                            MDFlatButton(
                                text="CANCEL",
                                theme_text_color="Custom",
                                text_color=get_color_from_hex(MeileColors.MEILE),
                                on_release=self.cancel_payment
                            ),
                        ]
                )
                self.dialog.open()
                yield 0.6
                self.start_payment_thread_firo(total_arrr)
                
            elif mu_coin in ["zano", "fusd", "bchx", "bnbx", "btcx", "daix", "ethx", "solx", "tonx"]:
                zaddress = self.check_invoice_status_zano(address=True, coin=mu_coin)
                
                price_api = GetPriceAPI()
                arrrusd = price_api.get_usd(mu_coin)
                cost = usd
                # Round to the precision the amount is rendered with, so a
                # small deposit is never shown in scientific notation.
                decimals = coin_decimals(mu_coin)
                total_arrr = round(float(cost) / float(arrrusd['price']), decimals)
                total_arrr_text = format_coin_amount(total_arrr, mu_coin, decimals)
                
                if self.dialog:
                    self.dialog.dismiss()
                    
                self.dialog = None
                    
                self.invoice_content = QRDialogZanoContent()
                self.invoice_content.ids.zaddress_field.text = zaddress
                self.invoice_content.ids.price_field.text = f"{total_arrr_text} {mu_coin}"
                self.invoice_content.ids.comment_field.text = self.zano_payment_id or self.ADDRESS
    
                # Generate QR Code
                QRcode = QRCode()
                aid = IBCTokens.ZANO_ASSETS[mu_coin]['asset_id']
                coin_uri = f"zano:{zaddress}?asset_id={aid}&tx_amount={total_arrr_text}"
                self.invoice_content.ids.qr_img.source = QRcode.generate_qr_code(coin_uri, mu_coin) 
    
                self.dialog = MDDialog(
                    title="Waiting for invoice to be paid...",
                    type="custom",
                    content_cls=self.invoice_content,
                    md_bg_color=get_color_from_hex(MeileColors.BLACK),
                    buttons=[
                            MDFlatButton(
                                text="CANCEL",
                                theme_text_color="Custom",
                                text_color=get_color_from_hex(MeileColors.MEILE),
                                on_release=self.cancel_payment
                            ),
                        ]
                )
                self.dialog.open()
                yield 0.6
                self.start_payment_thread_zano(total_arrr, mu_coin)
                
            elif mu_coin in ['zsd', 'zeph']:
                zaddress = self.check_invoice_status_zephyr(address=True)
                
                price_api = GetPriceAPI()
                arrrusd = price_api.get_usd(mu_coin)
                cost = usd
                total_arrr = round(float(cost) / float(arrrusd['price']),4)
                total_arrr_text = format_coin_amount(total_arrr, mu_coin)
                
                if self.dialog:
                    self.dialog.dismiss()
                    
                self.dialog = None
                    
                self.invoice_content = QRDialogContent()
                self.invoice_content.ids.zaddress_field.text = zaddress
                self.invoice_content.ids.price_field.text = f"{total_arrr_text} {mu_coin}"
    
                # Generate QR Code
                QRcode = QRCode()
                coin_uri = f"zephyr:{zaddress}?tx_amount={total_arrr_text}"
                self.invoice_content.ids.qr_img.source = QRcode.generate_qr_code(coin_uri, mu_coin) 
    
                self.dialog = MDDialog(
                    title="Waiting for invoice to be paid...",
                    type="custom",
                    content_cls=self.invoice_content,
                    md_bg_color=get_color_from_hex(MeileColors.BLACK),
                    buttons=[
                            MDFlatButton(
                                text="CANCEL",
                                theme_text_color="Custom",
                                text_color=get_color_from_hex(MeileColors.MEILE),
                                on_release=self.cancel_payment
                            ),
                        ]
                )
                self.dialog.open()
                yield 0.6
                self.start_payment_thread_zephyr(total_arrr, mu_coin)
            
        elif subscribe_dialog.pay_with == "now":
            if self.dialog:
                self.dialog.dismiss()
            self.dialog = None
            self.dialog = MDDialog(
                    title="Waiting for invoice to be paid...",
                    md_bg_color=get_color_from_hex(MeileColors.BLACK),
                    buttons=[
                        MDFlatButton(
                            text="CANCEL",
                            theme_text_color="Custom",
                            text_color=get_color_from_hex(MeileColors.MEILE),
                            on_release=self.cancel_payment
                        ),
                    ]
                )
            self.dialog.open()
            yield 0.6
            self.start_payment_thread_now(usd, mu_coin)

        else:
            MDDialog(text="[color=#FF0000]Please select a payment option[/color]").open()

        # self.dialog.dismiss()
        # self.dialog = None
        # self.dialog = MDDialog(title="Subscribing...\n\n%s\n %s" %( deposit, sub_node[1]))
        # self.dialog.open()

        # Run Subscription method
        # self.subscribe
        
    ''' In the future the following two routines should be merged
        into one with conditional logic to check which payment
        processor we are using
    '''
                
    def start_payment_thread(self, usd):
        self.stop_event.clear()
        self.invoice_thread = Thread(target=lambda: self.pay_meile_plan_with_btcpay(usd))
        self.invoice_thread.start()
        Clock.schedule_interval(self.check_thread_status, 0.1)
        
    def start_payment_thread_now(self, usd, coin):
        self.stop_event.clear()
        self.invoice_thread = Thread(target=lambda: self.pay_meile_plan_with_now(usd, coin))
        self.invoice_thread.start()
        Clock.schedule_interval(self.check_thread_status, 0.1)
        
    def start_payment_thread_pirate(self, arrr, coin):
        self.stop_event.clear()
        self.invoice_thread = Thread(target=lambda: self.pay_meile_plan_with_pirate(arrr, coin))
        self.invoice_thread.start()
        Clock.schedule_interval(self.check_thread_status, 0.1)
    
    def start_payment_thread_firo(self, firo):
        self.stop_event.clear()
        self.invoice_thread = Thread(target=lambda: self.pay_meile_plan_with_firo(firo))
        self.invoice_thread.start()
        Clock.schedule_interval(self.check_thread_status, 0.1)
        
    def start_payment_thread_zano(self, zano, coin):
        self.stop_event.clear()
        self.invoice_thread = Thread(target=lambda: self.pay_meile_plan_with_zano(zano, coin))
        self.invoice_thread.start()
        Clock.schedule_interval(self.check_thread_status, 0.1)
        
    def start_payment_thread_zephyr(self, zeph, coin):
        self.stop_event.clear()
        self.invoice_thread = Thread(target=lambda: self.pay_meile_plan_with_zephyr(zeph, coin))
        self.invoice_thread.start()
        Clock.schedule_interval(self.check_thread_status, 0.1)
        
    def check_thread_status(self, dt):
        if self.stop_event.is_set() and not self.invoice_thread.is_alive():
            return False  # Stop checking once the thread has finished

    @delayable
    def pay_meile_plan_with_wallet(self, deposit, mu_coin, usd, on_success: callable):
        print(f"Method: 'pay_meile_plan_with_wallet', usd: {usd}, {deposit} {mu_coin}")

        # moniker, naddress, deposit
        # spdialog = ProcessingSubDialog(sub_node[2], sub_node[1], f"{deposit}{mu_coin}" )
        self.dialog.dismiss()
        self.dialog = None
        self.dialog = MDDialog(
                title="Subscribing...",
                type="custom",
                # content_cls=spdialog,
                md_bg_color=get_color_from_hex(MeileColors.BLACK),
            )
        self.dialog.open()
        yield 0.6

        CONFIG = MeileGuiConfig.read_configuration(MeileGuiConfig, MeileGuiConfig.CONFFILE)
        KEYNAME = CONFIG['wallet'].get('keyname', '')

        hwf = HandleWalletFunctions()
        hwf_thread = Thread(target=lambda: hwf.send_2plan_wallet(KEYNAME, self.plan_id, mu_coin, int(round(float(deposit),4)*IBCTokens.SATOSHI)))
        hwf_thread.start()
        
        while hwf_thread.is_alive():
            print(".", end="")
            yield 0.5
        if hwf.returncode and len(hwf.returncode) == 2:
            result, output = hwf.returncode
            print("result", result)
            print("output", output)

        if result:
            if self.dialog:
                self.dialog.dismiss()
            self.dialog = None
            self.dialog = MDDialog(title="Finishing up...",
                                   md_bg_color=get_color_from_hex(MeileColors.BLACK)
                                   )
            if isinstance(output, str):
                self.dialog.text = output
            self.dialog.open()
            yield 0.6
            on_success()
        else:
            if self.dialog:
                self.dialog.dismiss()

            self.dialog = MDDialog(
                title = "Success" if result else "Failed",
                md_bg_color=get_color_from_hex(MeileColors.BLACK),
                buttons=[
                        MDFlatButton(
                            text="OK",
                            theme_text_color="Custom",
                            text_color=MeileColors.MEILE,
                            on_release=self.closeDialog
                        ),])
            if isinstance(output, str):
                self.dialog.text = output
            self.dialog.open()

    def pay_meile_plan_with_btcpay(self, usd):
        '''Create the BTCPay invoice of the plan and wait for its payment.

        The invoice is created with the create-only key of the store (see
        cli/btcpay.py) and quoted in USD, and its checkout page is opened in
        the browser of the user.  The app cannot read an invoice back, so the
        state is polled at the plan API, which holds the view-only key of the
        store (see check_invoice_status), and the subscription is added once
        the API answers that the invoice was paid.
        '''
        print(f"Method: 'pay_meile_plan_with_btcpay', usd: {usd}")

        # The wallet the subscription is for (the one /v1/add is called with,
        # see subscribe) is the buyer of the invoice: the plan API only credits
        # a BTCPay payment it can see on an invoice created for that wallet.
        self.btcpay_buyer = str(getattr(self, "ADDRESS", "") or "")

        btcpay = BTCPayGreenfield()
        try:
            self.new_invoice = btcpay.create_invoice(
                usd,
                metadata={"itemDesc"  : "MathNodes Subscription Plan",
                          "buyerName" : self.btcpay_buyer,
                          "buyerEmail": getattr(scrtsxx, "BTCPayEmail", "") or ""},
                checkout={"speedPolicy"         : "HighSpeed",
                          "defaultPaymentMethod": SMSConf.BTCPAY_DEFAULT_METHOD})
        except Exception as e:
            # Without an invoice there is nothing the user could pay.
            print("BTCPay invoice error: %s" % str(e))
            self.stop_event.set()
            Clock.schedule_once(lambda dt: self.update_ui_after_payment(True), 0)
            return

        self.btcpay_tx_id = str(self.new_invoice.get("id") or "")
        print("BTCPay invoice %s: %s"
              % (self.btcpay_tx_id, self.new_invoice.get("checkoutLink")))
        webbrowser.open(self.new_invoice.get("checkoutLink") or "")

        while not self.stop_event.is_set():
            sleep(10)
            self.check_invoice_status()

            if self.invoice_result['success']:
                self.stop_event.set()
                invoice_ref = self.btcpay_tx_id
                print(self.invoice_result)
                self.invoice_result = {"success" : False, "id": None }
                Clock.schedule_once(
                    lambda dt, ref=invoice_ref: self.update_ui_after_payment(False, invoice_ref=ref), 0)
                return

        if self.stop_event.is_set() and self.invoice_result['success']:
            print("Invoice has been paid.")
            Clock.schedule_once(
                lambda dt: self.update_ui_after_payment(False, invoice_ref=self.btcpay_tx_id), 0)
        elif self.stop_event.is_set():
            print("Payment process was canceled.")
            Clock.schedule_once(lambda dt: self.update_ui_after_payment(True), 0)

    def pay_meile_plan_with_now(self, usd, coin):
        print(f"Method: 'pay_meile_plan_with_now', usd: {usd}")
        mw = Meile.app.root.get_screen(WindowNames.MAIN_WINDOW)
        buyer = mw.address
        # ``coin`` is the drop-down value and may carry a network suffix
        # (e.g. ``usdt-bsc``).  NOWPayments expects a de-hyphenated pay
        # currency (``usdtbsc``), while the price API icon is remembered
        # under the original drop-down value.
        selected_coin = coin
        coin = coin.replace('-', '')
        
        
        Request = HTTPRequests.MakeRequest(TIMEOUT=120)
        http = Request.hadapter()
        
        headers = {
                "x-api-key": scrtsxx.NOWPAYMENTS,
                "Content-Type": "application/json"
                }
        
        USD = round(usd, 2)
        
        # Create the Invoice
        idata = {"price_amount": USD,
                "price_currency": "usd",
                "pay_currency" : "nano" if coin == "xno" else f"{coin}", 
                "order_id": f"{buyer}", 
                "order_description": "Meile Subscription Plan",
                "cancel_url": "https://nowpayments.io",
                }
        
        #print(idata)
        
        try:
            response = http.post(HTTParams.NOWINVOICE, headers=headers, json=idata)
            invoice_response = response.json()
            print(invoice_response)
            invoiceID = invoice_response['id']
            self.now_invoice_id = invoiceID
        except Exception as e:
            print(str(e))
            self.ret_now = (False, "Error creating NOW invoice request")
            return
        
        # Create the payment request from Invoice ID    
        pdata = {
                  "iid": int(invoiceID),
                  "pay_currency": f"{coin}",
                  "order_description": "Meile Subscription Plan",
                  "customer_email": f"{buyer}@sentinel.co"
                }
        
        #print(pdata)
        
        try:
            response = http.post(HTTParams.NOWPAYMENT, headers=headers, json=pdata)
            payment_response = response.json()
            print(payment_response)
            self.paymentID = payment_response['payment_id']
        except Exception as e:
            print(str(e))
            self.ret_now = (False, "Error creating NOW payment request")
            return
        
        
        pay_currency = payment_response.get('pay_currency', coin)
        
        # Resolve the currency logo on the worker thread so the UI thread
        # never blocks on a network download / rasterisation.  The icon URL
        # comes from the CoinStats response cached when the coin was selected
        # from the drop-down (see utils.nowcurrencies.remember_icon_url).
        self.now_pay_logo_path = None
        try:
            icon_url = get_icon_url(selected_coin) or get_icon_url(pay_currency)
            if not icon_url:
                icon_url = GetPriceAPI().get_usd(selected_coin).get('icon')
            self.now_pay_logo_path = get_currency_logo_path(
                selected_coin, logo_url=icon_url)
        except Exception as e:
            print(f"Error resolving NOWPayments logo: {e}")
        
        # Display the payment address and QR code inside the application
        # instead of redirecting the user to the browser.
        Clock.schedule_once(
            lambda dt: self.show_now_qr_dialog(
                payment_response.get('pay_address'),
                payment_response.get('pay_amount'),
                pay_currency), 0)
        
        try:
            headers = {
                        "x-api-key": scrtsxx.NOWPAYMENTS
                      }
            response = http.get(HTTParams.NOWSTATUS % self.paymentID, headers=headers)
            self.now_status = response.json()
        except Exception as e:
            print(str(e))
            self.ret_now = (False, "Error getting NOW invoice status")
            
        while not self.stop_event.is_set():
            sleep(10)
            self.check_invoice_status_now()
            
            if self.invoice_result['success']:
                self.stop_event.set()
                invoice_ref = self.now_invoice_id
                print(self.invoice_result)
                self.invoice_result = {"success" : False, "id": None }
                Clock.schedule_once(
                    lambda dt, ref=invoice_ref: self.update_ui_after_payment(False, invoice_ref=ref), 0)
                return
        
        if self.stop_event.is_set() and self.invoice_result['success']:
            print("Invoice has been paid.")
            Clock.schedule_once(
                lambda dt: self.update_ui_after_payment(False, invoice_ref=self.now_invoice_id), 0)
        elif self.stop_event.is_set():
            print("Payment process was canceled.")
            Clock.schedule_once(lambda dt: self.update_ui_after_payment(True), 0)
         
    def show_now_qr_dialog(self, pay_address, pay_amount, pay_currency):
        '''Display the NOWPayments deposit address and QR code inside the app.'''
        print(f"Method: 'show_now_qr_dialog', address: {pay_address}, amount: {pay_amount} {pay_currency}")
        
        if self.dialog:
            self.dialog.dismiss()
        self.dialog = None
        
        if not pay_address:
            self.dialog = MDDialog(
                title="Error creating NOW payment request",
                md_bg_color=get_color_from_hex(MeileColors.BLACK),
                buttons=[
                    MDFlatButton(
                        text="OK",
                        theme_text_color="Custom",
                        text_color=get_color_from_hex(MeileColors.MEILE),
                        on_release=self.cancel_payment
                    ),
                ]
            )
            self.dialog.open()
            return
        
        self.now_pay_address = pay_address
        self.now_pay_amount = pay_amount
        self.now_pay_currency = pay_currency
        
        self.invoice_content = QRDialogContent()
        self.invoice_content.ids.zaddress_field.text = str(pay_address)
        self.invoice_content.ids.price_field.text = f"{pay_amount} {pay_currency}"
        self.invoice_content.ids.status.text = "Waiting for payment..."
        
        # Generate QR Code
        QRcode = QRCode()
        self.invoice_content.ids.qr_img.source = QRcode.generate_payment_qr_code(
            str(pay_address), pay_currency, logo_path=self.now_pay_logo_path)
        
        self.dialog = MDDialog(
            title="Waiting for invoice to be paid...",
            type="custom",
            content_cls=self.invoice_content,
            md_bg_color=get_color_from_hex(MeileColors.BLACK),
            buttons=[
                    MDFlatButton(
                        text="CANCEL",
                        theme_text_color="Custom",
                        text_color=get_color_from_hex(MeileColors.MEILE),
                        on_release=self.cancel_payment
                    ),
                ]
        )
        self.dialog.open()
        
    def pay_meile_plan_with_pirate(self, arrr, coin):
        print(f"Method: 'pay_meile_plan_with_pirate', {coin}: {arrr}")
        
        self.zaddress_balance = 0
        self.mempool = False
        
        while not self.stop_event.is_set():
            sleep(10)
            self.check_invoice_status_pirate(invoice=True, arrr=arrr, coin=coin)
            
            if self.invoice_result['success']:
                self.stop_event.set()
                print(self.invoice_result)
                self.invoice_result = {"success" : False, "id": None }
                Clock.schedule_once(
                    lambda dt, amt=arrr, c=coin: self.update_ui_after_payment(False, amount=amt, coin=c), 0)
                return
        
        if self.stop_event.is_set() and self.invoice_result['success']:
            print("Invoice has been paid.")
            Clock.schedule_once(
                lambda dt: self.update_ui_after_payment(False, amount=arrr, coin=coin), 0)
        elif self.stop_event.is_set():
            print("Payment process was canceled.")
            Clock.schedule_once(lambda dt: self.update_ui_after_payment(True), 0)
              
    def pay_meile_plan_with_firo(self, firo):
        print(f"Method: 'pay_meile_plan_with_pirate', firo: {firo}")
        
        self.saddress_confirmed_balance = 0
        self.mempool = False
        
        while not self.stop_event.is_set():
            sleep(10)
            self.check_invoice_status_firo(invoice=True, firo=firo)
            
            if self.invoice_result['success']:
                self.stop_event.set()
                print(self.invoice_result)
                self.invoice_result = {"success" : False, "id": None }
                Clock.schedule_once(
                    lambda dt, amt=firo: self.update_ui_after_payment(False, amount=amt, coin="Firo"), 0)
                return
        
        if self.stop_event.is_set() and self.invoice_result['success']:
            print("Invoice has been paid.")
            Clock.schedule_once(
                lambda dt: self.update_ui_after_payment(False, amount=firo, coin="Firo"), 0)
        elif self.stop_event.is_set():
            print("Payment process was canceled.")
            Clock.schedule_once(lambda dt: self.update_ui_after_payment(True), 0)
            
    def pay_meile_plan_with_zano(self, zano, coin):
        print(f"Method: 'pay_meile_plan_with_zano', {coin} : {zano}")
        
        self.saddress_confirmed_balance = 0
        self.mempool = False
        
        while not self.stop_event.is_set():
            sleep(10)
            self.check_invoice_status_zano(invoice=True, zano=zano, coin=coin)
            
            if self.invoice_result['success']:
                self.stop_event.set()
                print(self.invoice_result)
                self.invoice_result = {"success" : False, "id": None }
                Clock.schedule_once(
                    lambda dt, amt=zano, c=coin: self.update_ui_after_payment(False, amount=amt, coin=c), 0)
                return
        
        if self.stop_event.is_set() and self.invoice_result['success']:
            print("Invoice has been paid.")
            Clock.schedule_once(
                lambda dt: self.update_ui_after_payment(False, amount=zano, coin=coin), 0)
        elif self.stop_event.is_set():
            print("Payment process was canceled.")
            Clock.schedule_once(lambda dt: self.update_ui_after_payment(True), 0)
            
    def pay_meile_plan_with_zephyr(self, zeph, coin):
        print(f"Method: 'pay_meile_plan_with_zeph', {coin}: {zeph}")
        
        self.zaddress_balance = 0
        self.mempool = False
        
        while not self.stop_event.is_set():
            sleep(10)
            self.check_invoice_status_zephyr(invoice=True, zeph=zeph, coin=coin)
            
            if self.invoice_result['success']:
                self.stop_event.set()
                print(self.invoice_result)
                self.invoice_result = {"success" : False, "id": None }
                Clock.schedule_once(
                    lambda dt, amt=zeph, c=coin: self.update_ui_after_payment(False, amount=amt, coin=c), 0)
                return
        
        if self.stop_event.is_set() and self.invoice_result['success']:
            print("Invoice has been paid.")
            Clock.schedule_once(
                lambda dt: self.update_ui_after_payment(False, amount=zeph, coin=coin), 0)
        elif self.stop_event.is_set():
            print("Payment process was canceled.")
            Clock.schedule_once(lambda dt: self.update_ui_after_payment(True), 0)
        
    
    ''' In the future the following three routines should be merged
        into one with conditional logic to check which payment
        processor we are using
    '''
        
    def check_invoice_status(self):
        '''Ask the plan API whether the BTCPay invoice was paid.

        The app carries a create-only key of the store, so it cannot read the
        invoice it just created; the plan API holds the view-only key and
        answers "paid" for an invoice in "Processing" (paid in full, but not
        settled yet - the 0 confirmation state of a HighSpeed store) or
        "Settled" that was created for this wallet.  Runs on the payment
        worker thread.
        '''
        print("Checking if invoice is paid...")
        Request = HTTPRequests.MakeRequest(TIMEOUT=HTTParams.BTCPAY_TIMEOUT)
        http = Request.hadapter()

        data = {"data": {"invoice": self.btcpay_tx_id,
                         "buyer"  : self.btcpay_buyer}}
        try:
            response = http.post(HTTParams.PLAN_API + HTTParams.API_INVOICE_STATUS,
                                 json=data,
                                 auth=MeilePlanAPI.auth())
            status = response.json()
        except Exception as e:
            print("BTCPay invoice check error: %s" % str(e))
            return

        print(status)
        if not isinstance(status, dict):
            return

        state = str(status.get("state") or "").lower()
        if status.get("paid") or state in SMSConf.BTCPAY_PAID:
            self.invoice_result = {"success" : True, "id": self.btcpay_tx_id}

    def check_invoice_status_now(self):
        print("Checking if invoice is paid...")
        Request = HTTPRequests.MakeRequest(TIMEOUT=120)
        http = Request.hadapter()
        
        try:
            headers = {
                        "x-api-key": scrtsxx.NOWPAYMENTS
                      }
            response = http.get(HTTParams.NOWSTATUS % self.paymentID, headers=headers)
            self.now_status = response.json()
            print(self.now_status)
        except Exception as e:
            print(str(e))
            self.ret_now = (False, "Error getting NOW invoice status")
            return
        
        payment_status = self.now_status.get('payment_status')
        
        # Refresh the in-app QR dialog whenever the payment status changes
        if payment_status != self.now_payment_status:
            self.now_payment_status = payment_status
            pay_currency = self.now_status.get('pay_currency', self.now_pay_currency)
            try:
                pay_amount = float(self.now_status.get('pay_amount') or 0)
                actually_paid = float(self.now_status.get('actually_paid') or 0)
            except (TypeError, ValueError):
                pay_amount = 0
                actually_paid = 0
            remaining_amt = round(pay_amount - actually_paid, 8)
            Clock.schedule_once(
                lambda dt: self.update_payment_ui(remaining_amt, pay_currency, payment_status), 0)
        
        if payment_status in ["confirming", "confirmed", "sending", "finished"]:
            self.invoice_result = {"success" : True, "id": self.now_status['payment_id'] }
          
    def check_invoice_status_pirate(self, address=False, coin="arrr", invoice=False, arrr=0):
        Request = HTTPRequests.MakeRequest(TIMEOUT=120)
        http = Request.hadapter()
        
        def check_balance(conf: int):
            try: 
                data = {'address' : f"{self.zaddress}",
                        'conf'    : conf}
                print(data)
                if coin == "arrr":
                    endpoint = '/v1/pirate/getbalance'
                elif coin == "pivx":
                    endpoint = '/v1/pivx/getbalance'
                response = http.post(HTTParams.PLAN_API + endpoint, json=data, auth=MeilePlanAPI.auth())
                self.zaddress_balance = float(response.json()['result'])
                
                if self.zaddress_balance > 0:
                    self.mempool = True
                else:
                    self.mempool = False
                    
            except Exception as e:
                print(str(e))
                
        if address == True:
            print("Getting new pirate chain address...")

            try: 
                if coin == "arrr":
                    endpoint = '/v1/pirate/newaddress'
                elif coin == "pivx":
                    endpoint = '/v1/pivx/newaddress'
                response = http.get(HTTParams.PLAN_API + endpoint, auth=MeilePlanAPI.auth())
                self.zaddress = response.json()['result']
                return self.zaddress
            except Exception as e:
                print(str(e))
                self.zaddress = "NULL"
                return self.zaddress
            
        elif invoice == True:
            if not self.mempool:
                print(f"Checking balance of: {self.zaddress}")
                check_balance(0)
                    
            elif self.mempool and self.zaddress_balance < arrr:
                remaining_amt = float(arrr) - float(self.zaddress_balance)
                Clock.schedule_once(lambda dt: self.update_payment_ui(remaining_amt, coin))                
                check_balance(0)
                
            else:
                remaining_amt = float(arrr) - float(self.zaddress_balance)
                Clock.schedule_once(lambda dt: self.update_payment_ui(remaining_amt, coin))
                check_balance(1)
                if self.zaddress_balance >= arrr:
                    self.invoice_result = {"success" : True, "id": self.zaddress_balance }
    
                    
    def check_invoice_status_firo(self, address=False, invoice=False, firo=0):
        Request = HTTPRequests.MakeRequest(TIMEOUT=120)
        http = Request.hadapter()
    
        def check_balance():
            try: 
                data = {'address': f"{self.saddress}"}
                print(data)
                endpoint = '/v1/firo/getsparkbalance'
                response = http.post(
                    HTTParams.PLAN_API + endpoint,
                    json=data,
                    auth=MeilePlanAPI.auth()
                )
                if response.status_code == 200:
                    self.saddress_unconfirmed_balance = float(
                        float(response.json()['result']['unconfirmedBalance: ']) / IBCTokens.SATOSHI_BTC
                    )
                    self.saddress_confirmed_balance = float(
                        float(response.json()['result']['availableBalance: ']) / IBCTokens.SATOSHI_BTC
                    )
                    print(f"Unconfirmed: {self.saddress_unconfirmed_balance}, "
                          f"Confirmed: {self.saddress_confirmed_balance}")
                if self.saddress_unconfirmed_balance > 0 or self.saddress_confirmed_balance > 0:
                    self.mempool = True
                elif self.saddress_unconfirmed_balance == 0 and self.saddress_confirmed_balance == 0:
                    self.mempool = False
    
            except Exception as e:
                print(str(e))
    
        def check_instantlock(amount):
            """
            Check if a transaction with the given amount has instantlock enabled.
            Returns True if instantlock is True, False otherwise.
            """
            try:
                data = {'amount': amount}
                endpoint = '/v1/firo/getsparktxs'
                response = http.post(
                    HTTParams.PLAN_API + endpoint,
                    json=data,
                    auth=MeilePlanAPI.auth()
                )
                if response.status_code == 200:
                    result = response.json()
                    if result.get('success') and result.get('instantlock'):
                        return True
                return False
            except Exception as e:
                print(f"Error checking instantlock: {str(e)}")
                return False
    
        if address == True:
            print("Getting new firo spark address...")
            try: 
                endpoint = '/v1/firo/newsparkaddress'
                response = http.get(
                    HTTParams.PLAN_API + endpoint,
                    auth=MeilePlanAPI.auth()
                )
                if response.status_code == 200:
                    self.saddress = response.json()['result'][0]
                    return self.saddress
            except Exception as e:
                print(str(e))
                self.saddress = "NULL"
                return self.saddress
    
        elif invoice == True:
            if not self.mempool:
                print(f"Checking balance of: {self.saddress}")
                check_balance()
    
            elif self.mempool:
                # Calculate total balance (confirmed + unconfirmed)
                total_balance = (
                    float(self.saddress_unconfirmed_balance) + 
                    float(self.saddress_confirmed_balance)
                )
    
                if total_balance < firo:
                    # Not enough balance yet, update UI with remaining amount
                    remaining_amt = float(firo) - total_balance
                    Clock.schedule_once(
                        lambda dt: self.update_payment_ui(remaining_amt, "firo")
                    )
                    check_balance()
                else:
                    # Total balance meets or exceeds required amount
                    # Check if the transaction has instantlock
                    remaining_amt = float(firo) - total_balance
                    Clock.schedule_once(
                        lambda dt: self.update_payment_ui(remaining_amt, "firo")
                    )
    
                    # Use total_balance to check instantlock status
                    # (accounts for users sending a little extra)
                    if check_instantlock(total_balance):
                        print(f"InstantLock confirmed for amount: {total_balance}")
                        self.invoice_result = {
                            "success": True,
                            "id": total_balance
                        }
                    else:
                        # InstantLock not yet confirmed, keep checking
                        print("No instantLock")
                        check_balance()
                        if self.saddress_confirmed_balance >= firo:
                            self.invoice_result = {"success" : True, "id": self.saddress_confirmed_balance }
        
    def check_invoice_status_zano(self, address=False, coin="zano", invoice=False, zano=0):
        THRESHOLD = 0.00001
        Request = HTTPRequests.MakeRequest(TIMEOUT=120)
        http = Request.hadapter()
        
        def check_balance():
            try: 
                self.zheight = None
                data = {'address' : f"{self.ADDRESS}",
                        'coin'    : coin}
                print(data)    
                endpoint = '/v1/zano/gettxs'
                response = http.post(HTTParams.PLAN_API + endpoint, json=data, auth=MeilePlanAPI.auth())
                print(response.json())
                self.zaddress_balance = float(response.json()['result'])
                
                if response.json()['height']:
                    self.zheight = int(response.json()['height'])
                
                if self.zaddress_balance > 0:
                    self.mempool = True
                else:
                    self.mempool = False
                    
            except Exception as e:
                print(str(e))
                
        if address == True:
            print("Getting new Zano integrated address...")

            try:
                data = {'address': f"{self.ADDRESS}"}
                print(data)
                endpoint = '/v1/zano/getaddress'
                response = http.post(
                    HTTParams.PLAN_API + endpoint,
                    json=data,
                    auth=MeilePlanAPI.auth()
                )
                result = response.json()
                print(result)

                if result.get('result'):
                    # The payment id is generated server side and embedded in
                    # the integrated address, so show the one that came back.
                    self.zano_payment_id = result.get('payment_id')
                    return result['result']
                else:
                    self.zano_payment_id = None
                    return IBCTokens.ZANO_WALLET

            except Exception as e:
                print(str(e))
                self.zano_payment_id = None
                return IBCTokens.ZANO_WALLET

        elif invoice == True:
            if not self.mempool:
                print(f"Checking txs of : {IBCTokens.ZANO_WALLET}")
                check_balance()
                    
            elif self.mempool and self.zaddress_balance < zano:            
                check_balance()
                remaining_amt = round(float(zano) - float(self.zaddress_balance),4)
                Clock.schedule_once(lambda dt: self.update_payment_ui(remaining_amt, coin))    
                
            else:
                check_balance()
                remaining_amt = round(float(zano) - float(self.zaddress_balance),4)
                Clock.schedule_once(lambda dt: self.update_payment_ui(remaining_amt, coin))
                if remaining_amt <= THRESHOLD and self.zheight and self.zheight != 0:
                    self.invoice_result = {"success" : True, "id": self.zaddress_balance }
                    
    def check_invoice_status_zephyr(self, address=False, coin="zsd", invoice=False, zeph=0):
        Request = HTTPRequests.MakeRequest(TIMEOUT=120)
        http = Request.hadapter()
    
        def check_balance(conf: int):
            try:
                data = {
                    'index': self.zephyr_index,
                    'amount': zeph,
                    'asset': coin.upper()
                }
                print(data)
    
                endpoint = '/v1/zephyr/getbalance'
                response = http.post(
                    HTTParams.PLAN_API + endpoint,
                    json=data,
                    auth=MeilePlanAPI.auth()
                )
    
                result = response.json()
                self.zephyr_success = result.get('success', False)
                self.zephyr_confirmations = result.get('confirmations', 0)
                self.zephyr_difference = result.get('difference', zeph)
    
                if self.zephyr_confirmations == 0 and self.zephyr_difference < zeph:
                    self.mempool = True
                else:
                    self.mempool = False
    
            except Exception as e:
                print(str(e))
    
        if address == True:
            print("Getting new Zephyr address...")
    
            try:
                endpoint = '/v1/zephyr/newaddress'
                response = http.get(
                    HTTParams.PLAN_API + endpoint,
                    auth=MeilePlanAPI.auth()
                )
                result = response.json()
    
                if result.get('success'):
                    self.zephyr_address = result['address']
                    self.zephyr_index = result['index']
                    return self.zephyr_address
                else:
                    self.zephyr_address = "NULL"
                    self.zephyr_index = None
                    return self.zephyr_address
    
            except Exception as e:
                print(str(e))
                self.zephyr_address = "NULL"
                self.zephyr_index = None
                return self.zephyr_address
    
        elif invoice == True:
            if not self.mempool:
                print(f"Checking balance of index: {self.zephyr_index}")
                check_balance(0)
    
            elif self.mempool and not self.zephyr_success:
                remaining_amt = self.zephyr_difference
                Clock.schedule_once(lambda dt: self.update_payment_ui(remaining_amt, coin))
                check_balance(0)
    
            else:
                remaining_amt = self.zephyr_difference
                Clock.schedule_once(lambda dt: self.update_payment_ui(remaining_amt, coin))
                check_balance(1)
    
                if self.zephyr_success and self.zephyr_confirmations >= 1:
                    self.invoice_result = {
                        "success": True,
                        "id": self.zephyr_index,
                        "confirmations": self.zephyr_confirmations
                    }
    
    def update_payment_ui(self, remaining_amt, coin, payment_status=None):
        status_messages = {
            "waiting": "Waiting for payment...",
            "partially_paid": "Deposit detected, but not full amount... waiting for remaining balance...",
            "confirming": "Deposit detected... waiting for confirmations...",
            "confirmed": "Payment confirmed... waiting for completion...",
            "sending": "Payment confirmed... sending funds...",
            "finished": "Payment complete!",
            "failed": "Payment failed. Please try again.",
            "refunded": "Payment was refunded.",
            "expired": "Invoice expired. Please try again.",
        }
        
        message = status_messages.get(payment_status)
        
        if message is None:
            if remaining_amt > 0:
                message = "Deposit detected, but not full amount... waiting for remaining balance..."
            else:
                message = "Deposit detected... waiting for confirmations..."
        
        if self.dialog:
            self.dialog.title = message
        
        if self.invoice_content:
            self.invoice_content.ids.status.text = message
            if payment_status in (None, "partially_paid"):
                self.invoice_content.ids.price_field.text = f"{format_coin_amount(remaining_amt, coin)} {coin}"
            
    def update_ui_after_payment(self, canceled, invoice_ref=None, amount=None, coin=None):
        if canceled:
            if self.dialog:
                self.dialog.title = "Payment was canceled."
                self.dialog.buttons[0].text = "OK"
        else:
            if self.dialog:
                self.dialog.dismiss()
                self.dialog = None
            self.dialog = MDDialog(
                title=self.paid_dialog_title(invoice_ref, amount, coin),
                md_bg_color=get_color_from_hex(MeileColors.BLACK),
            )
            self.dialog.open()

            # Simulate some delay before calling on_success_subscription
            Clock.schedule_once(self.call_on_success_subscription, 0.6)

    def paid_dialog_title(self, invoice_ref=None, amount=None, coin=None):
        '''Build the "payment detected" dialog title.

        Prefer the invoice/order number.  Payment methods that settle directly
        to an address (pirate, firo, zano, zephyr) have no invoice number, so
        fall back to the amount and coin that was paid.
        '''
        if invoice_ref:
            return f"Invoice {invoice_ref} has been marked as paid! Finishing up..."
        if amount is not None:
            label = f"{format_coin_amount(amount, coin)} {coin}".strip() if coin else format_coin_amount(amount)
            return f"Payment of {label} received! Finishing up..."
        return "Payment received! Finishing up..."
            
    def call_on_success_subscription(self, dt):
        if not self.payg:
            if self.on_success_subscription:
                self.on_success_subscription()
        else:
            if self.on_success_subscription_payg:
                self.on_success_subscription_payg()
                
    def closeDialog(self, inst):
        self.dialog.dismiss()
        self.dialog = None
        
    def cancel_payment(self, *args):
        self.stop_event.set()
        if self.invoice_thread:
            self.invoice_thread.join()  # Wait for the thread to finish

        # Close the dialog if needed
        if self.dialog:
            self.dialog.dismiss()


class NodeCarousel(MDBoxLayout):
    moniker         = StringProperty()
    address         = StringProperty()
    gb_prices       = StringProperty()
    hr_prices       = StringProperty()
    download        = StringProperty()
    upload          = StringProperty()
    connected_peers = StringProperty()
    max_peers       = StringProperty()
    protocol        = StringProperty()
    version         = StringProperty()
    handshake       = StringProperty()
    health_check    = StringProperty("Checking...")
    isp_type        = StringProperty()
    node_formula    = StringProperty()
    votes           = StringProperty()
    score           = NumericProperty()
    location        = StringProperty()
    download_norm   = NumericProperty(0)
    upload_norm     = NumericProperty(0)
    dialog          = None
    
    def __init__(self, node, **kwargs):
        super(NodeCarousel, self).__init__()
        
        mw = Meile.app.root.get_screen(WindowNames.MAIN_WINDOW)
        if node:
            mw.NodeCarouselData = {"moniker"   : node[NodeKeys.NodesInfoKeys[0]],
                                   "address"   : node[NodeKeys.NodesInfoKeys[1]],
                                   "gb_prices" : node[NodeKeys.NodesInfoKeys[2]],
                                   "hr_prices" : node[NodeKeys.NodesInfoKeys[3]],
                                   "protocol"  : node[NodeKeys.NodesInfoKeys[13]]}
            
            gbprices = node[NodeKeys.NodesInfoKeys[2]].split(',')
            hrprices = node[NodeKeys.NodesInfoKeys[3]].split(',')
            
            self.gb_prices = ""
            self.hr_prices = ""
            
            for g in gbprices:
                self.gb_prices = self.gb_prices + g.lstrip() + '\n'
            
            for h in hrprices:
                self.hr_prices = self.hr_prices + h.lstrip() + '\n'
                
            
            self.moniker         = node[NodeKeys.NodesInfoKeys[0]]
            self.address         = node[NodeKeys.NodesInfoKeys[1]]
            #self.download        = format_byte_size(node[NodeKeys.NodesInfoKeys[8]])+ "/s"
            #self.upload          = format_byte_size(node[NodeKeys.NodesInfoKeys[9]])+ "/s"
            self.set_bandwidth(node[NodeKeys.NodesInfoKeys[8]], node[NodeKeys.NodesInfoKeys[9]])
            
            self.connected_peers = str(node[NodeKeys.NodesInfoKeys[10]])
            self.max_peers       = str(node[NodeKeys.NodesInfoKeys[11]])
            self.protocol        = node[NodeKeys.NodesInfoKeys[13]]
            self.version         = node[NodeKeys.NodesInfoKeys[14]]
            self.handshake       = str(node[NodeKeys.NodesInfoKeys[12]])
            #self.health_check    = self.GetHealthCheck(node[NodeKeys.NodesInfoKeys[1]])
            Thread(target=self.run_health_check_async, args=(self.address,), daemon=True).start()
            self.isp_type        = node[NodeKeys.NodesInfoKeys[15]] if node[NodeKeys.NodesInfoKeys[15]] else "Unknown" 
            self.node_formula    = str(node[NodeKeys.NodesInfoKeys[18]]) if node[NodeKeys.NodesInfoKeys[18]] else "0"
            self.votes           = str(node[NodeKeys.NodesInfoKeys[17]]) if node[NodeKeys.NodesInfoKeys[17]] else "0"
            self.score           = float(node[NodeKeys.NodesInfoKeys[16]]) if node[NodeKeys.NodesInfoKeys[16]] else "0"
            self.location        = f"[b]Location:[/b] {node[NodeKeys.NodesInfoKeys[5]]}, {node[NodeKeys.NodesInfoKeys[4]]}"
            
            try:
                lat = node[NodeKeys.NodesInfoKeys[6]]
                lon = node[NodeKeys.NodesInfoKeys[7]]
                self.ids.mapview.center_on(float(lat),float(lon))
            except Exception as e:
                print(str(e))
                
            self.ids.mapview.map_source = MapSource(
                url=MeileColors.CARTO_MAP + f"?key={scrtsxx.CARTO_API}",
                cache_key="cartodarknew2",
                min_zoom=0,
                max_zoom=20,
                attribution="© CARTO",
            )
            Clock.schedule_once(lambda dt: self._init_map(lat, lon, 7), 0.1)
            Clock.schedule_once(lambda dt: self.animate_bars(), 0.1)
            
    def _init_map(self, lat, lon, zoom=7):
        mv = self.ids.mapview
        mv.zoom = zoom
        mv.center_on(lat, lon)
        
    def animate_bars(self):
        Animation(
            value=self.download_norm * 100,
            d=2.2,
            t="out_cubic",
        ).start(self.ids.dl_bar)
    
        Animation(
            value=self.upload_norm * 100,
            d=2.2,
            t="out_cubic",
        ).start(self.ids.ul_bar)
    
        Animation(
            value=float(self.score)*10,
            d=2.2,
            t="out_cubic",
        ).start(self.ids.score_bar)
        
    def set_bandwidth(self, download_bytes, upload_bytes):
        # store raw
        self._download_raw = download_bytes
        self._upload_raw = upload_bytes
    
        # formatted display (your helper)
        self.download = format_byte_size(download_bytes) + "/s"
        self.upload = format_byte_size(upload_bytes) + "/s"
    
        # normalize to 1 GiB/s scale
        gib = (1024 ** 3) / 2
    
        self.download_norm = min(download_bytes / gib, 1.0)
        self.upload_norm = min(upload_bytes / gib, 1.0)
        
    def get_font(self):
        Config = MeileGuiConfig()
        return Config.resource_path(MeileColors.FONT_FACE)
    
    def get_button(self, text):
        Config = MeileGuiConfig()
        if text == "info":
            return Config.resource_path(MeileColors.GETINFO_BUTTON)
        elif text == "subscribe":
            return Config.resource_path(MeileColors.SUBSCRIBE_BUTTON)
            
    def run_health_check_async(self, address):
        result = self.GetHealthCheck(address)
        Clock.schedule_once(lambda dt: setattr(self, 'health_check', result))
        
    def GetHealthCheck(self, address):
        try:
            Request = HTTPRequests.MakeRequest(TIMEOUT=2.7)
            http = Request.hadapter()
            r = http.get(HTTParams.HEALTH_CHECK % address)
            if r.status_code == 200:
                data = r.json()['data']
                if data['isHealthy']:
                    return "Passed"
                else:
                    return "Failed"
            else:
                return "Error"
        except:
            return "Error"   
        
    def get_realtime_of_node(self, naddress):   
        
        Request = HTTPRequests.MakeRequest(TIMEOUT=2.7)
        http = Request.hadapter()
        endpoint = "/sentinel/nodes/" + naddress.lstrip().rstrip()
        MeileConfig = MeileGuiConfig()
        try:
            '''
            Add get from config.ini for API when settings is  merged. 
            '''
            requests.packages.urllib3.disable_warnings(category=InsecureRequestWarning)
            CONFIG = MeileConfig.read_configuration(MeileConfig.CONFFILE)
            API = CONFIG['network'].get('api', HTTParams.APIURL)
            r = http.get(API + endpoint)
            remote_url = r.json()['node']['remote_url']
            start = timer()
            r = http.get(remote_url + "/status", verify=False)
            end = timer()
            latency = int(round((end-start), 4)*1000)
            print(remote_url)
    
            NodeInfoJSON = r.json()
            NodeInfoDict = {}
            
            NodeInfoDict['connected_peers'] = NodeInfoJSON['result']['peers']
            NodeInfoDict['max_peers']       = NodeInfoJSON['result']['qos']['max_peers']
            NodeInfoDict['version']         = NodeInfoJSON['result']['version']
            NodeInfoDict['city']            = NodeInfoJSON['result']['location']['city']
            NodeInfoDict['latency']         = latency

        except Exception as e:
            print(str(e))
            return None


        if not self.dialog:
            self.dialog = MDDialog(
                md_bg_color=get_color_from_hex(MeileColors.BLACK),
                text='''
                    City: %s
                    Connected Peers:  %s  
                    Max Peers: %s  
                    Node Version: %s 
                    Latency: %sms
                    ''' % (NodeInfoDict['city'], 
                           NodeInfoDict['connected_peers'],
                           NodeInfoDict['max_peers'],
                           NodeInfoDict['version'],
                           NodeInfoDict['latency']),
  
                buttons=[
                    MDRaisedButton(
                        text="OKAY",
                        theme_text_color="Custom",
                        text_color=get_color_from_hex(MeileColors.BLACK),
                        on_release= self.closeDialog,
                    )
                ],
            )
        self.dialog.open()
        
    @mainthread
    def subscribe_to_node(self, price, hourly_price, naddress, moniker):
        print("Running NodeCarousel.subscribe_to_node()...")
        subtype_dialog = SubTypeDialog(self,price,hourly_price,moniker, naddress)
        
        #subscribe_dialog = SubscribeContent(price, moniker , naddress )
        self.dialog = None
        self.dialog = MDDialog(
                type="custom",
                content_cls=subtype_dialog,
                md_bg_color=get_color_from_hex(MeileColors.BLACK),
                )
        self.dialog.open()

    @delayable
    def subscribe(self, subscribe_dialog, *kwargs):
        sub_node = subscribe_dialog.return_deposit_text()
        spdialog = ProcessingSubDialog(sub_node[2], sub_node[1], sub_node[0] )
        deposit = self.reparse_coin_deposit(sub_node[0], sub_node[-1])
        
        mw = Meile.app.root.get_screen(WindowNames.MAIN_WINDOW)
        mw.SubCaller = True
        try:
            self.dialog.dismiss()
            self.dialog = None
        except:
            mw.dialog.dismiss()
            mw.dialog = None
            
        if sub_node[-1] == "xmr":
            # The card is only used as a vehicle for the PAYG invoice, it is
            # never rendered, so the plan metadata stays empty.
            plan_sub = PlanCard("payg", "1", "1", deposit, "1.jpg", "420", "", "0",
                                denom=sub_node[-1])
            plan_sub.subscribe(None, payg=True, payg_dialog=subscribe_dialog, data=sub_node)
            
        else:        
            self.dialog = MDDialog(
                    title="Subscribing...",
                    type="custom",
                    content_cls=spdialog,
                    md_bg_color=get_color_from_hex(MeileColors.BLACK),
                )
            self.dialog.open()
            yield 0.6
    
            CONFIG = MeileGuiConfig.read_configuration(MeileGuiConfig, MeileGuiConfig.CONFFILE)        
            KEYNAME = CONFIG['wallet'].get('keyname', '')
            
            hwf = HandleWalletFunctions()
            t = Thread(target=lambda: hwf.subscribe(KEYNAME, sub_node[1], deposit, sub_node[3], sub_node[4]))
            t.start()
            
            while t.is_alive():
                print(".", end="")
                sys.stdout.flush()
                yield 0.5
            self.dialog.dismiss()
            if hwf.returncode[0]:
                mw.connect_routine(node=sub_node[1], 
                                   protocol=self.protocol,
                                   sub_deposit=deposit,
                                   units=sub_node[3],
                                   hourly=sub_node[4],
                                   price = hwf.price,
                                   moniker=sub_node[2])
            else:
                self.dialog = MDDialog(
                    title="Error Processing subscription: %s" % hwf.returncode[1],
                    md_bg_color=get_color_from_hex(MeileColors.BLACK),
                    buttons=[
                            MDFlatButton(
                                text="OK",
                                theme_text_color="Custom",
                                text_color=Meile.app.theme_cls.primary_color,
                                on_release=self.closeDialog
                            ),])
                self.dialog.open()
                
            
            '''    
            try: 
                if hwf.returncode[0]:
                    self.dialog.dismiss()
                    self.dialog = MDDialog(
                        title="Successful!",
                        md_bg_color=get_color_from_hex(MeileColors.BLACK),
                        buttons=[
                                MDFlatButton(
                                    text="OK",
                                    theme_text_color="Custom",
                                    text_color=Meile.app.theme_cls.primary_color,
                                    on_release=self.closeDialogReturnToSubscriptions
                                ),])
                    self.dialog.open()
        
                else:
                    self.dialog.dismiss()
                    self.dialog = MDDialog(
                    title="Error: %s" % "No Wallet found. Please create a wallet within the app first." if hwf.returncode[1] == 1337 else hwf.returncode[1],
                    md_bg_color=get_color_from_hex(MeileColors.BLACK),
                    buttons=[
                            MDFlatButton(
                                text="OK",
                                theme_text_color="Custom",
                                text_color=Meile.app.theme_cls.primary_color,
                                on_release=self.closeDialog
                            ),])
                    self.dialog.open()
            except AttributeError as e:
                print(str(e))
                self.dialog.dismiss()
                self.dialog = MDDialog(
                title="Error Processing subscription",
                md_bg_color=get_color_from_hex(MeileColors.BLACK),
                buttons=[
                        MDFlatButton(
                            text="OK",
                            theme_text_color="Custom",
                            text_color=Meile.app.theme_cls.primary_color,
                            on_release=self.closeDialog
                        ),])
                self.dialog.open()
            '''
                    
    def reparse_coin_deposit(self, deposit, coin):
        ibcaddy = self.check_ibc_denom(coin)
        if ibcaddy == "xmr":
            print("Paying with Monero gateway")
            return deposit
        else:
            return str(deposit) + str(ibcaddy)
            
    def check_ibc_denom(self, coin):
        if coin == "xmr":
            return coin
        
        for k,val in IBCTokens.ibc_mu_coins.items():
            if k == coin:
                mu_coin = val
                
        for key,v in IBCTokens.IBCUNITTOKEN.items():
            if key == mu_coin:
                return v
    
    def switch_carousel(self):
        mw = Meile.app.root.get_screen(WindowNames.MAIN_WINDOW)
        mw.clear_node_carousel()
        mw.carousel.remove_widget(self)
        mw.carousel.load_slide(mw.carousel.slides[-1])
        
    def closeDialogReturnToSubscriptions(self,inst):
        self.dialog.dismiss()
        self.dialog = None
        mw = Meile.app.root.get_screen(WindowNames.MAIN_WINDOW)
        mw.NodeTree.SubResult = []
        
        if mw.SubCaller:
            mw.switch_to_sub_window()
                
        else:
            mw.clear_node_carousel()
            
    def closeDialog(self, inst):
        try:
            self.dialog.dismiss()
            self.dialog = None
        except Exception as e:
            print(str(e))
            self.dialog = None
            
    def themed_border(self, alpha=0.35):
        c = get_color_from_hex(MeileColors.MEILE)
        return [c[0], c[1], c[2], alpha]

#class WalletCoinRow(MDCard,RectangularElevationBehavior,ThemableBehavior, HoverBehavior):
class WalletCoinRow(MDCard,HoverBehavior):
    logo = StringProperty('')
    text = StringProperty('')
    
class RowContainer(MDBoxLayout):
    logo = StringProperty('')
    text = StringProperty('')
        
'''
Recycler of the node cards after clicking country
'''
#class RecycleViewRow(MDCard,RectangularElevationBehavior,ThemableBehavior, HoverBehavior):
class RecycleViewRow(MDCard,HoverBehavior):
    dialog = None
    node_data = ObjectProperty()
    #node_types = ObjectProperty()
    #node_scores = ObjectProperty()
    #node_formula = ObjectProperty()
    
    def get_font(self):
        Config = MeileGuiConfig()
        return Config.resource_path(MeileColors.FONT_FACE)
    
    def on_enter(self, *args):
        self.md_bg_color = get_color_from_hex(MeileColors.ROW_HOVER)
        Window.set_system_cursor('hand')
        
    def on_leave(self, *args):
        self.md_bg_color = get_color_from_hex(MeileColors.DIALOG_BG_COLOR)
        Window.set_system_cursor('arrow')
 
    def closeDialogReturnToSubscriptions(self,inst):
        self.dialog.dismiss()
        self.dialog = None
        mw = Meile.app.root.get_screen(WindowNames.MAIN_WINDOW)
        Meile.app.root.transition = SlideTransition(direction = "down")
        Meile.app.root.current = WindowNames.MAIN_WINDOW
        mw.SubResult = []
    
    def closeDialog(self, inst):
        try:
            self.dialog.dismiss()
            self.dialog = None
        except Exception as e:
            print(str(e))
            self.dialog = None
            
    def switch_to_node_carousel(self, node_data):
        mw = Meile.app.root.get_screen(WindowNames.MAIN_WINDOW)
        NodeWidget = NodeCarousel(name=WindowNames.NODE_CAROUSEL, node=node_data)
        mw.carousel.add_widget(NodeWidget)
        mw.carousel.load_slide(NodeWidget)

class MDMapCountryButton(MDFillRoundFlatButton, HoverBehavior):
    def on_enter(self, *args):
        self.md_bg_color = get_color_from_hex("#fcb711")
        Window.set_system_cursor('arrow')
        
    def on_leave(self, *args):
        '''The method will be called when the mouse cursor goes beyond
        the borders of the current widget.'''

        self.md_bg_color = get_color_from_hex(MeileColors.BLACK)
        Window.set_system_cursor('arrow')

class LoadingSpinner(MDFloatLayout):
    angle = NumericProperty(0)
    def __init__(self, **kwargs):
        super(LoadingSpinner, self).__init__(**kwargs)
        anim = Animation(angle = 360, duration=2) 
        anim += Animation(angle = 360, duration=2)
        anim.repeat = True
        anim.start(self)
        
    def on_angle(self, item, angle):
        if angle == 360:
            item.angle = 0
            
    def get_spinner_image(self):
        Config = MeileGuiConfig()
        return Config.resource_path(MeileColors.SPINNER)


class SessionCard(MDCard):
    '''
    One session of the wallet as it is on chain (see SessionsScreen).

    The card renders what QuerySessionsForAccount answers for a session (the
    answer of the current chain is unpacked by
    HandleWalletFunctions.get_sessions) and, while the session is still ACTIVE
    and its credentials are stored on disk, offers the RECONNECT button that
    brings that session up again without creating (and paying for) a new one.

    The node of the session is described with the moniker, country and flag
    the node tree of the main screen holds for it.
    '''

    session_id      = StringProperty("")
    # Upper case status of the session: ACTIVE, INACTIVE_PENDING, INACTIVE
    status          = StringProperty("")
    status_color    = StringProperty(MeileColors.INACTIVE_DIALOG_BG_COLOR)
    # Moniker of the session's node, its address while the node tree does not
    # know the node (see SessionsScreen.node_info)
    node_label      = StringProperty("")
    node_address    = StringProperty("")
    # Country of the node and the flag shipped for it (imgs/flags), both empty
    # while the country is unknown
    country         = StringProperty("")
    flag_source     = StringProperty("")
    protocol        = StringProperty("")
    # Rendered strings: "12.00 MiB of 1.00 GiB" used and "3h 20m" left
    data_text       = StringProperty("")
    duration_text   = StringProperty("")
    # Only a session that can be brought up again gets the button
    can_reconnect   = BooleanProperty(False)

    session         = ObjectProperty(None, allownone=True)
    sessions_screen = ObjectProperty(None, allownone=True)

    def request_reconnect(self):
        '''Ask the Sessions screen to reconnect to this session.'''
        if self.sessions_screen is not None and self.session is not None:
            self.sessions_screen.reconnect(self.session)
