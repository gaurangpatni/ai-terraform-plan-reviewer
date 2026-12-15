# Scenario "debug-vm": a VM to replay drive logs, with a public IP and SSH
# open to the internet "for the weekend". New resources only.
# Expected review: HIGH. SSH from the internet; cost up by a D4s_v5 VM,
# its OS disk and a public IP.
resource "azurerm_public_ip" "replay" {
  name                = "pip-replay-${local.name_prefix}"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  allocation_method   = "Static"
  sku                 = "Standard"
  tags                = local.tags
}

resource "azurerm_network_interface" "replay" {
  name                = "nic-replay-${local.name_prefix}"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  tags                = local.tags

  ip_configuration {
    name                          = "primary"
    subnet_id                     = azurerm_subnet.tools.id
    private_ip_address_allocation = "Dynamic"
    public_ip_address_id          = azurerm_public_ip.replay.id
  }
}

resource "azurerm_linux_virtual_machine" "replay" {
  name                            = "vm-replay-${local.name_prefix}"
  resource_group_name             = azurerm_resource_group.main.name
  location                        = azurerm_resource_group.main.location
  size                            = "Standard_D4s_v5"
  admin_username                  = "replay"
  disable_password_authentication = true
  network_interface_ids           = [azurerm_network_interface.replay.id]
  encryption_at_host_enabled      = true
  tags                            = local.tags

  admin_ssh_key {
    username   = "replay"
    public_key = "ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAABAQCm4O0km0IDlJNufkEIjgTex+7iCA5XMuAvuATqvmip7ZQxvZ5wQytw2sxg7QVOwAEWgmDaFjFIOAorG0dQJZFgrZODv8JNWk5rIBNNK687ezE8/ButvL80Ah5druCv9I3XeIzNBusMkigG/5r5f9WU6fwo25MjwrarWc0uDx/cwk8DR6fBM9j5vm4QEuWo55xroG/d1CjgNWfCLjQBBmDxMa+pDWLDovjK1nt8n1QyID9DnML+zr1AeBbglRM9NS9YjfKgogt34wCJwFy2a1HMVQ9USkUYcRqWCgDxsUxMTJq0pplM2XhcQ8sGwtuuPhFiVsVOz5KD2nmfxMjIZ8AR replay-debug"
  }

  os_disk {
    caching              = "ReadWrite"
    storage_account_type = "StandardSSD_LRS"
    disk_size_gb         = 64
  }

  source_image_reference {
    publisher = "Canonical"
    offer     = "ubuntu-24_04-lts"
    sku       = "server"
    version   = "latest"
  }
}

resource "azurerm_network_security_rule" "tools_ssh_from_internet" {
  name                        = "allow-ssh-weekend"
  resource_group_name         = azurerm_resource_group.main.name
  network_security_group_name = azurerm_network_security_group.tools.name
  priority                    = 110
  direction                   = "Inbound"
  access                      = "Allow"
  protocol                    = "Tcp"
  source_port_range           = "*"
  destination_port_range      = "22"
  source_address_prefix       = "Internet"
  destination_address_prefix  = "*"
}
